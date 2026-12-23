package fr.p308.lanceur.drive

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/** Temps de conduite, heures à risque et pauses. */
class VigilanceTest {
    private var now = 1_800_000_000_000L
    private var elapsed = 10_000L
    private val events = mutableListOf<Vigilance.Event>()

    @Before fun propre() {
        Vigilance.clear()
        now = 1_800_000_000_000L
        elapsed = 10_000L
        events.clear()
    }

    private fun run(minutes: Int, kmh: Float, hour: Int = 10, limit: Int = 120) {
        repeat(minutes * 60) {
            now += 1000; elapsed += 1000
            Vigilance.tick(kmh, now, elapsed, hour, limit)?.let { events += it }
        }
    }

    @Test fun deuxHeuresDeJourPuisRappels() {
        run(118, 90f)
        assertTrue(events.isEmpty())
        run(4, 90f)
        assertEquals(1, events.single().level)
        run(27, 90f)
        assertEquals("pas de rappel avant 30 min", 1, events.size)
        run(5, 90f)
        assertEquals(2, events.last().level)
        assertEquals(2, Vigilance.state.value.level)
    }

    @Test fun plusTotLaNuit() {
        run(42, 90f, hour = 3)
        assertEquals(1, events.single().level)
        assertTrue(events.single().night)
        assertTrue(events.single().drivenMin in 39..41)
    }

    @Test fun unQuartDHeureDArretRemetAZero() {
        run(100, 90f)
        run(16, 0f)
        assertEquals(0, Vigilance.state.value.drivenMin)
        run(60, 90f)
        assertTrue(events.isEmpty())
    }

    @Test fun unArretCourtNeSuffitPas() {
        run(100, 90f)
        run(10, 0f)
        run(22, 90f)
        assertEquals(1, events.size)
    }

    @Test fun autoradioEndormiPendantLaPause() {
        run(100, 90f)
        now += 3_600_000; elapsed += 3_600_000
        run(30, 90f) // la vitesse d'avant la veille est encore là au premier relevé
        assertTrue(events.isEmpty())
        assertTrue(Vigilance.state.value.drivenMin in 29..30)
    }

    @Test fun appliRelanceeEnRoute() {
        Vigilance.restore(6600.0, 110.0, 0, 0.0, now - 60_000)
        run(12, 90f)
        assertEquals("1 h 50 déjà roulées : alerte 10 min après", 1, events.size)
    }

    @Test fun appliRelanceeLeLendemain() {
        Vigilance.restore(6600.0, 110.0, 1, 6600.0, now - 8 * 3_600_000L)
        run(30, 90f)
        assertTrue(events.isEmpty())
        assertEquals(0, Vigilance.state.value.level)
    }

    @Test fun horlogeFausseAuReveil() {
        // L'autoradio repart parfois en avril 2025 : l'heure affichée ne veut rien dire, puis elle saute d'un coup.
        now = 1_745_978_400_000L
        run(50, 90f, hour = 4)
        assertTrue("heure fausse : pas de coefficient de nuit", events.isEmpty())
        now = 1_800_000_000_000L
        run(50, 90f)
        assertTrue("le saut d'horloge n'est pas une pause", Vigilance.state.value.drivenMin >= 98)
    }

    @Test fun durees() {
        assertEquals("48 min", Vigilance.duration(48))
        assertEquals("2 h 05", Vigilance.duration(125))
        assertEquals("2 heures 5 minutes", Vigilance.spoken(125))
        assertEquals("1 heure", Vigilance.spoken(60))
    }
}
