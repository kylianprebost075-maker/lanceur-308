"""Tests de l'écoute du volant : décodage, verdict, et séance complète sur une fausse voiture."""
import io
import json
import socket
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import ecoute_volant as v
import obd_explorer as o


class Decodage(unittest.TestCase):
    """Trame 305 et lignes abîmées."""

    def test_angle_signe(self):
        self.assertEqual(v.decoder_volant(bytes.fromhex("012C0A07050A00"))["angle"], 30.0)
        self.assertEqual(v.decoder_volant(bytes.fromhex("FED40A07050A00"))["angle"], -30.0)
        self.assertIsNone(v.decoder_volant(bytes.fromhex("7FFF0A07050A00")))

    def test_lignes_abimees_ignorees(self):
        self.assertEqual(v.lire_trame("305 01 2C"), (0x305, b"\x01\x2c"))
        for ligne in ("305 01 2", "BUFFER FULL", "", "30 01", "305", "05 01 02 <DATA ERROR"):
            self.assertIsNone(v.lire_trame(ligne), ligne)

    def test_pertes(self):
        self.assertEqual(v.pertes([14, 15, 0, 1]), 0.0)
        self.assertAlmostEqual(v.pertes([0, 2, 4, 6]), 0.5)


class Securite(unittest.TestCase):
    """L'écoute n'ouvre pas de brèche dans la liste blanche de l'explorateur."""

    def test_liste_blanche_inchangee(self):
        for c in v.COMMANDES_ECOUTE:
            self.assertFalse(o.commande_autorisee(c), c)

    def test_rien_n_est_demande_a_la_voiture_pendant_l_ecoute(self):
        """Un vrai flux : seuls ATMA et un retour chariot partent vers le boîtier, même après « BUFFER FULL »."""
        pc, boitier = socket.socketpair()
        recu = []

        def faux_boitier():
            boitier.settimeout(3)
            recu.append(boitier.recv(64))
            boitier.sendall(b"305 00 0A 0A 07 01 0A 00\r305 00 1")
            boitier.sendall(b"4 0A 07 02 0A 00\rBUFFER FULL\r\r>")
            recu.append(boitier.recv(64))
            boitier.sendall(b"305 00 1E 0A 07 03 0A 00\r")
            recu.append(boitier.recv(64))
            boitier.sendall(b"STOPPED\r\r>")

        fil = threading.Thread(target=faux_boitier)
        fil.start()
        with tempfile.TemporaryDirectory() as d:
            elm = o.Elm(type("T", (), {"sock": pc})(), o.Journal(Path(d) / "j.txt"))
            trames = v.ecouter(elm, None, 0.8)
        fil.join()
        pc.close(), boitier.close()
        self.assertEqual(recu, [b"ATMA\r", b"ATMA\r", b"\r"])
        self.assertEqual([v.decoder_volant(x)["angle"] for _, _, x in trames], [1.0, 2.0, 3.0])


class SeanceComplete(unittest.TestCase):
    """De la connexion au résultat, sans voiture."""

    def lancer(self, transport):
        with tempfile.TemporaryDirectory() as d, redirect_stdout(io.StringIO()):
            r = v.seance(transport, Path(d), demander=lambda _t: "")
            dossier = next(Path(d).iterdir())
            self.assertEqual(json.loads((dossier / "resultat.json").read_text(encoding="utf-8"))["volant"], r["volant"])
            self.assertIn("gauche;", (dossier / "trames.csv").read_text(encoding="utf-8"))
        return r

    def test_volant_trouve(self):
        r = self.lancer(v.SimulationVolant())
        self.assertTrue(r["volant"]["trouve"])
        self.assertAlmostEqual(r["volant"]["gauche"], 520, delta=6)
        self.assertAlmostEqual(r["volant"]["droite"], -520, delta=6)
        self.assertEqual(r["cadence"]["regime_lu"], "10/10")

    def test_autre_trame_proposee(self):
        r = self.lancer(v.SimulationVolant(avec_305=False))
        self.assertFalse(r["volant"]["trouve"])
        self.assertEqual((r["candidats"][0]["trame"], r["candidats"][0]["octets"]), ("2AB", "2-3"))

    def test_trame_presente_mais_figee(self):
        fige = [(0.0, 0x305, bytes.fromhex("00000007010000"))] * 50
        self.assertFalse(v.verdict_305({"droit": fige, "gauche": fige, "droite": fige})["trouve"])


if __name__ == "__main__":
    unittest.main()
