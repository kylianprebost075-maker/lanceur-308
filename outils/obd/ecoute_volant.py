"""Cherche l'angle du volant sur la prise OBD de la 308, en ÉCOUTE seule.

Le vLinker est branché (broches 6 et 14) sur le réseau du moteur, de l'ABS et de la direction assistée : les trois ont
répondu le 09/11/2026. D'après PSA-RE (buses/AEE2004.full/HS.IS/305.yml), la trame 305 y porte l'angle du volant
100 fois par seconde : octets 1-2 = angle signé en dixièmes de degré (positif vers la gauche), octet 3 = vitesse de
rotation (× 4 °/s), octet 5 = compteur de 0 à 15 (4 bits du bas). À CONFIRMER : jamais lu sur cette voiture.

Pendant l'écoute, aucune question n'est posée à la voiture : le boîtier reste silencieux (ATCSM1) et recopie ce qui
passe (ATMA). Ces deux commandes sont permises ici seulement ; la liste blanche d'obd_explorer les refuse toujours.
La dernière mesure (« cadence ») demande en plus le régime (010C), comme le fait déjà le Lanceur.

À lancer à l'ARRÊT, frein à main serré, moteur tournant (direction douce) :
  python ecoute_volant.py [--simulation] [--mac AA:BB:...]
Tout avance avec la touche Entrée. Résultat dans outils/obd/journaux/ (jamais publié).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import socket
import statistics
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import obd_explorer as o  # noqa: E402

ID_VOLANT = 0x305
COMMANDES_ECOUTE = ("ATCSM1", "ATMA")

GESTES = [
    ("droit", "Volant DROIT, n'y touche pas"),
    ("gauche", "Tourne à GAUCHE à fond, doucement, puis remets droit"),
    ("droite", "Tourne à DROITE à fond, doucement, puis remets droit"),
    ("petits", "Petites corrections, comme sur l'autoroute (quelques degrés de chaque côté)"),
]


def lire_trame(ligne: str) -> tuple[int, bytes] | None:
    """(identifiant, octets) d'une ligne recopiée par le boîtier, ou None si elle est coupée ou illisible."""
    jetons = ligne.strip().split()
    if len(jetons) < 2 or not re.fullmatch(r"[0-9A-F]{3}", jetons[0]):
        return None
    if len(jetons) > 9 or not all(re.fullmatch(r"[0-9A-F]{2}", j) for j in jetons[1:]):
        return None
    return int(jetons[0], 16), bytes(int(j, 16) for j in jetons[1:])


def decoder_volant(octets: bytes) -> dict | None:
    """Angle (degrés), vitesse de rotation et compteur de la trame 305 ; None si le capteur dit « invalide »."""
    if len(octets) < 5:
        return None
    angle = int.from_bytes(octets[0:2], "big", signed=True)
    if angle == 0x7FFF or abs(angle) > 7800:
        return None
    return {"angle": angle / 10, "vitesse": octets[2] * 4, "compteur": octets[4] & 0x0F}


def ecouter(elm: o.Elm, arret: threading.Event | None, secondes: float) -> list[tuple[float, int, bytes]]:
    """Recopie ce qui passe sur le réseau jusqu'à `arret` ou `secondes`. N'envoie rien à la voiture."""
    debut = time.monotonic()
    trames: list[tuple[float, int, bytes]] = []
    elm.journal.ecrire(">>", "ATMA (écoute)")

    def fini() -> bool:
        return time.monotonic() - debut >= secondes or (arret is not None and arret.is_set())

    if isinstance(elm.t, SimulationVolant):
        lignes = elm.t.ecouter(fini)
        return [(t, *f) for t, ligne in lignes if (f := lire_trame(ligne))]

    sock = elm.t.sock
    reste, en_ecoute = b"", False
    while not fini():
        if not en_ecoute:
            sock.sendall(b"ATMA\r")
            en_ecoute = True
        sock.settimeout(0.2)
        try:
            morceau = sock.recv(4096)
        except socket.timeout:
            continue
        if not morceau:
            raise ConnectionError("liaison Bluetooth fermée")
        t = round(time.monotonic() - debut, 3)
        reste += morceau
        if b">" in reste:  # « BUFFER FULL » : trop de trames d'un coup, le boîtier s'est arrêté, on relance
            reste, en_ecoute = reste.replace(b">", b"\r"), False
        *lignes, reste = re.split(rb"[\r\n]+", reste)
        for ligne in lignes:
            f = lire_trame(ligne.decode("ascii", "replace"))
            if f:
                trames.append((t, *f))
    if en_ecoute:
        # N'importe quel caractère arrête l'écoute ; il va au boîtier, pas à la voiture.
        sock.sendall(b"\r")
        fin, tampon = time.monotonic() + 2, b""
        while time.monotonic() < fin and b">" not in tampon:
            sock.settimeout(0.3)
            try:
                tampon += sock.recv(4096)
            except socket.timeout:
                pass
    elm.journal.ecrire("<<", f"{len(trames)} trames en {time.monotonic() - debut:.1f} s")
    return trames


def pertes(compteurs: list[int]) -> float:
    """Part des trames manquées (0 à 1), d'après les sauts du compteur 0-15."""
    if len(compteurs) < 2:
        return 0.0
    attendues = sum(((b - a) % 16) or 16 for a, b in zip(compteurs, compteurs[1:]))
    return max(0.0, 1 - (len(compteurs) - 1) / attendues)


def verdict_305(gestes: dict[str, list[tuple[float, int, bytes]]]) -> dict:
    """La trame 305 suit-elle vraiment le volant ? Juge sur les gestes, pas sur la seule présence de la trame."""
    angles = {}
    for nom, trames in gestes.items():
        angles[nom] = [d["angle"] for _, i, x in trames if i == ID_VOLANT and (d := decoder_volant(x))]
    if not all(angles.get(n) for n in ("droit", "gauche", "droite")):
        return {"trouve": False, "raison": "pas assez de trames 305"}
    repos = statistics.median(angles["droit"])
    ecart = {n: max((a - repos for a in angles[n]), key=abs) for n in ("gauche", "droite")}
    bruit = max(angles["droit"]) - min(angles["droit"])
    ok = abs(ecart["gauche"]) > 200 and abs(ecart["droite"]) > 200 and ecart["gauche"] * ecart["droite"] < 0 and bruit < 15
    return {"trouve": ok, "repos": repos, "gauche": round(ecart["gauche"], 1), "droite": round(ecart["droite"], 1),
            "bruit_volant_droit": round(bruit, 1),
            "petits": round(max(angles["petits"]) - min(angles["petits"]), 1) if angles.get("petits") else None,
            "raison": "l'angle suit les gestes" if ok else "la trame existe mais ne suit pas les gestes"}


def chercher_candidats(gestes: dict[str, list[tuple[float, int, bytes]]]) -> list[dict]:
    """Si 305 ne convient pas : toute valeur de 16 bits qui part d'un côté à gauche et de l'autre à droite."""
    valeurs: dict[tuple[int, int], dict[str, list[int]]] = {}
    for nom, trames in gestes.items():
        for _, ident, x in trames:
            for k in range(len(x) - 1):
                valeurs.setdefault((ident, k), {}).setdefault(nom, []).append(int.from_bytes(x[k:k + 2], "big", signed=True))
    trouves = []
    for (ident, k), v in valeurs.items():
        if not all(len(v.get(n, [])) >= 3 for n in ("droit", "gauche", "droite")):
            continue
        repos = statistics.median(v["droit"])
        bruit = max(v["droit"]) - min(v["droit"])
        g, d = (max((a - repos for a in v[n]), key=abs) for n in ("gauche", "droite"))
        # Un volant tourne sans à-coup : une valeur qui saute d'un bout à l'autre est un morceau de nombre, pas l'angle.
        saut = max(abs(b - a) for n in ("gauche", "droite") for a, b in zip(v[n], v[n][1:]))
        if saut > 0.25 * max(abs(g), abs(d)):
            continue
        if g * d < 0 and min(abs(g), abs(d)) > max(50, 10 * bruit) and max(abs(g), abs(d)) < 3 * min(abs(g), abs(d)):
            trouves.append({"trame": f"{ident:03X}", "octets": f"{k + 1}-{k + 2}", "gauche": g, "droite": d, "bruit": bruit})
    return sorted(trouves, key=lambda c: -min(abs(c["gauche"]), abs(c["droite"])) / (1 + c["bruit"]))


class SimulationVolant(o.TransportSimulation):
    """Fausse 308 qui tourne le volant, pour essayer sans la voiture. `avec_305=False` : trame absente."""

    def __init__(self, avec_305: bool = True):
        super().__init__()
        self.avec_305, self.geste, self.n = avec_305, "droit", 0

    def ecouter(self, fini) -> list[tuple[float, str]]:
        """Deux secondes de trames d'un coup, selon le geste en cours."""
        lignes = []
        for k in range(200):
            x = k / 199
            haut = 1 - abs(2 * x - 1)
            angle = {"droit": 0, "gauche": 5200 * haut, "droite": -5200 * haut, "petits": 40 * (-1) ** (k // 25)}[self.geste]
            self.n = (self.n + 1) % 16
            if self.avec_305:
                octets = int(angle).to_bytes(2, "big", signed=True) + bytes([10, 0x07, self.n, 10, 0])
                lignes.append((k / 100, "305 " + octets.hex(" ").upper()))
            else:
                octets = bytes([1]) + int(angle).to_bytes(2, "big", signed=True) + bytes([0])
                lignes.append((k / 100, "2AB " + octets.hex(" ").upper()))
            lignes.append((k / 100, "208 1A 2B 00 00"))
            if k == 50:
                lignes.append((k / 100, "305 00 0"))  # ligne coupée, comme le boîtier en donne parfois
        if fini is not None and not fini():
            time.sleep(0.01)
        return lignes


def pendant_le_geste(elm: o.Elm, consigne: str, demander=input) -> list[tuple[float, int, bytes]]:
    """Écoute du premier au deuxième appui sur Entrée (30 s au plus)."""
    demander(f"\n{consigne}.\n  Entrée pour COMMENCER… ")
    arret, sortie, erreur = threading.Event(), [], []

    def travail():
        try:
            sortie.extend(ecouter(elm, arret, 30))
        except Exception as e:  # noqa: BLE001 - rendu à l'appelant, le fil ne doit pas mourir en silence
            erreur.append(e)

    fil = threading.Thread(target=travail)
    fil.start()
    demander("  … vas-y. Entrée quand c'est FINI ")
    arret.set()
    fil.join()
    if erreur:
        raise erreur[0]
    print(f"  {len(sortie)} trames reçues")
    return sortie


def mesurer_cadence(elm: o.Elm, tours: int = 10) -> dict:
    """Combien de fois par seconde lire à la fois le volant et le régime : c'est ce que ferait le Lanceur en roulant."""
    debut, angles, regimes = time.monotonic(), 0, 0
    for _ in range(tours):
        for c in ("ATCAF0", f"ATCRA{ID_VOLANT:03X}"):
            elm.brut(c)
        angles += any(i == ID_VOLANT for _, i, _x in ecouter(elm, None, 0.15))
        for c in ("ATCAF1", "ATCRA"):
            elm.brut(c)
        regimes += any(len(c) >= 4 and c[1] == 0x0C for c in elm.demander("010C", 1.0).values())
    duree = max(0.001, time.monotonic() - debut)
    return {"tours_par_seconde": round(tours / duree, 1), "angle_lu": f"{angles}/{tours}", "regime_lu": f"{regimes}/{tours}"}


def seance(transport, racine: Path, demander=input) -> dict:
    """Déroule toute l'écoute et enregistre trames et résultat."""
    dossier = racine / f"{dt.datetime.now():%Y-%m-%d_%Hh%M%S}_volant"
    dossier.mkdir(parents=True)
    elm = o.Elm(transport, o.Journal(dossier / "journal.txt"))
    boitier = elm.initialiser()
    print(f"Boîtier : {boitier['version']}, {boitier['tension']}")
    elm.journal.ecrire(">>", "ATCSM1")
    silence = elm.t.echanger("ATCSM1", 2.0).strip()
    elm.journal.ecrire("<<", silence)
    elm.brut("ATCAF0")

    print("Je regarde quelles trames passent (5 s)…")
    elm.brut("ATCRA")
    elm.brut("ATCF000")
    elm.brut("ATCM000")  # aucun filtre : tout le réseau
    vues: dict[int, int] = {}
    for _, i, _x in ecouter(elm, None, 0.1 if isinstance(transport, SimulationVolant) else 5):
        vues[i] = vues.get(i, 0) + 1
    print(f"  {len(vues)} sortes de trames : {' '.join(f'{i:03X}' for i in sorted(vues)) or 'aucune'}")

    # La trame peut être ratée dans la masse : on l'écoute seule avant de conclure.
    elm.brut(f"ATCRA{ID_VOLANT:03X}")
    seule = ecouter(elm, None, 0.1 if isinstance(transport, SimulationVolant) else 2)
    presente = any(i == ID_VOLANT for _, i, _x in seule)
    print("  Trame 305 (volant) : " + ("PRÉSENTE" if presente else "absente, je cherche ailleurs"))
    if not presente:
        elm.brut("ATCF000")
        elm.brut("ATCM000")

    gestes = {}
    for nom, consigne in GESTES:
        if isinstance(transport, SimulationVolant):
            transport.geste = nom
        gestes[nom] = pendant_le_geste(elm, consigne, demander)
    resultat = {"date": f"{dt.datetime.now():%Y-%m-%d %H:%M}", "boitier": boitier, "silencieux": silence,
                "trames_vues": {f"{i:03X}": n for i, n in sorted(vues.items())}, "volant": verdict_305(gestes)}
    if presente:
        compteurs = [d["compteur"] for _, i, x in gestes["gauche"] if i == ID_VOLANT and (d := decoder_volant(x))]
        resultat["trames_perdues_pct"] = round(100 * pertes(compteurs))
        resultat["cadence"] = mesurer_cadence(elm)
    if not resultat["volant"]["trouve"]:
        resultat["candidats"] = chercher_candidats(gestes)[:8]

    with (dossier / "trames.csv").open("w", encoding="utf-8") as f:
        f.write("geste;temps_s;trame;octets\n")
        for nom, trames in gestes.items():
            f.writelines(f"{nom};{t};{i:03X};{x.hex(' ').upper()}\n" for t, i, x in trames)
    (dossier / "resultat.json").write_text(json.dumps(resultat, ensure_ascii=False, indent=2), encoding="utf-8")

    v = resultat["volant"]
    print("\n=== RÉSULTAT ===")
    if v["trouve"]:
        print(f"ANGLE DU VOLANT TROUVÉ : {v['gauche']:+.0f}° à gauche, {v['droite']:+.0f}° à droite, "
              f"petites corrections {v['petits']}°.")
        print(f"Trames perdues : {resultat['trames_perdues_pct']} %. Avec le régime en plus : "
              f"{resultat['cadence']['tours_par_seconde']} lectures par seconde.")
    elif resultat["candidats"]:
        print("La trame 305 ne convient pas, mais d'autres suivent le volant : "
              + ", ".join(f"{c['trame']} octets {c['octets']}" for c in resultat["candidats"]))
    else:
        print(f"Angle du volant introuvable ({v['raison']}).")
    print(f"Enregistré dans {dossier}")
    return resultat


def main(argv=None) -> int:
    """Ouvre le boîtier (ou la fausse voiture) et lance la séance."""
    p = argparse.ArgumentParser(description="Cherche l'angle du volant sur la prise OBD (écoute seule).")
    p.add_argument("--simulation", action="store_true", help="fausse voiture, sans boîtier")
    p.add_argument("--mac", help="adresse Bluetooth du vLinker (sinon trouvée dans Windows)")
    p.add_argument("--dossier", default=str(o.DOSSIER_DEFAUT))
    a = p.parse_args(argv)
    if a.simulation:
        transport = SimulationVolant()
    else:
        mac = a.mac or o.trouver_mac_vlinker()
        if not mac:
            print("vLinker introuvable : l'associer d'abord dans le Bluetooth de Windows (vLinker MC-Android, code 1234).")
            return 1
        transport = None
        for essai in range(1, 5):
            try:
                transport = o.TransportRfcomm(mac)
                break
            except OSError as e:
                # L'autoradio garde le boîtier pour lui quelques secondes après la fermeture du Lanceur.
                print(f"  essai {essai}/4 : boîtier occupé ou éteint ({e})")
                time.sleep(4)
        if transport is None:
            print("Connexion au vLinker impossible.")
            return 1
    try:
        seance(transport, Path(a.dossier))
    finally:
        transport.fermer()
    return 0


if __name__ == "__main__":
    sys.exit(main())
