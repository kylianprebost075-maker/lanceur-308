package fr.p308.lanceur.drive

import android.content.Context
import android.content.SharedPreferences
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/** [drivenMin] : minutes de conduite depuis la dernière vraie pause. [level] : 0 rien, 1 pause conseillée, 2 pause urgente. */
data class VigilanceState(val drivenMin: Int = 0, val level: Int = 0)

/**
 * Risque de somnolence (v0.51) : conseille une pause d'après le temps de conduite et l'heure.
 *
 * CE N'EST PAS une détection de la somnolence. Les systèmes d'usine (règlement UE 2021/1341) analysent les
 * corrections du volant et la position dans la voie ; cet autoradio ne reçoit ni l'angle du volant ni une caméra. On
 * reprend donc l'alerte de temps de conduite (2 h sans pause chez Peugeot), en comptant plus vite aux heures où
 * l'horloge biologique fait baisser la vigilance. Les coefficients de [weight] sont un choix prudent, pas une mesure.
 *
 * Une pause = 15 min sans rouler (même durée que la remise à zéro du règlement). Logique vérifiée par VigilanceTest.
 */
object Vigilance {
    const val BREAK_S = 15 * 60.0
    private const val MOVING_KMH = 5f
    /** Trou entre deux appels : l'autoradio dormait, donc la voiture ne roulait pas. */
    private const val SLEEP_GAP_S = 30.0
    /** Avant 2026, l'horloge de l'autoradio n'est pas encore à l'heure (elle repart en 2025 après une coupure). */
    private const val CLOCK_OK_MS = 1_767_225_600_000L

    data class Event(val level: Int, val drivenMin: Int, val night: Boolean)

    private val _state = MutableStateFlow(VigilanceState())
    val state: StateFlow<VigilanceState> = _state.asStateFlow()

    private var prefs: SharedPreferences? = null
    private var drivenS = 0.0
    private var loadMin = 0.0
    private var stillS = 0.0
    private var level = 0
    private var lastAlertS = 0.0
    private var lastElapsedMs = -1L
    private var firstElapsedMs = -1L
    /** Heure du dernier roulage enregistrée avant le redémarrage de l'appli ; 0 = rien à vérifier. */
    private var restoredAtMs = 0L
    private var lastSaveS = 0.0

    /** Demandé par le bouton « Voir » des Réglages, affiché par le service. */
    @Volatile var previewAsked = false

    /** Combien compte une minute de conduite à l'heure [hour] ; null = heure inconnue. */
    fun weight(hour: Int?): Double = when (hour) {
        null -> 1.0
        in 2..5 -> 3.0          // creux principal de la nuit
        22, 23, 0, 1 -> 1.5
        13, 14, 15 -> 1.25      // creux de l'après-midi
        else -> 1.0
    }

    @Synchronized
    fun init(ctx: Context) {
        val p = ctx.getSharedPreferences("vigilance", Context.MODE_PRIVATE)
        prefs = p
        clear()
        restore(p.getFloat("driven", 0f).toDouble(), p.getFloat("load", 0f).toDouble(), p.getInt("level", 0),
            p.getFloat("alertAt", 0f).toDouble(), p.getLong("movedAt", 0L))
    }

    /** Reprend une conduite commencée avant un redémarrage de l'appli. */
    @Synchronized
    internal fun restore(driven: Double, load: Double, lvl: Int, alertAt: Double, movedAtMs: Long) {
        drivenS = driven; loadMin = load; level = lvl; lastAlertS = alertAt; lastSaveS = driven
        restoredAtMs = if (driven > 0) movedAtMs else 0L
        publish()
    }

    @Synchronized
    internal fun clear() {
        lastElapsedMs = -1L; firstElapsedMs = -1L; restoredAtMs = 0L; stillS = 0.0
        rested()
    }

    private fun rested() {
        drivenS = 0.0; loadMin = 0.0; level = 0; lastAlertS = 0.0; lastSaveS = 0.0
        publish()
    }

    private fun publish() { _state.value = VigilanceState((drivenS / 60).toInt(), level) }

    /**
     * Chaque seconde (service). [elapsedMs] : temps depuis l'allumage, veille comprise (l'horloge, elle, peut sauter).
     * [hour] : heure locale. [limitMin] : durée conseillée de jour. Renvoie l'alerte à annoncer, ou null.
     */
    @Synchronized
    fun tick(kmh: Float, nowMs: Long, elapsedMs: Long, hour: Int, limitMin: Int): Event? {
        val clockOk = nowMs >= CLOCK_OK_MS
        if (firstElapsedMs < 0) firstElapsedMs = elapsedMs
        val dt = if (lastElapsedMs < 0) 0.0 else ((elapsedMs - lastElapsedMs) / 1000.0).coerceAtLeast(0.0)
        lastElapsedMs = elapsedMs

        if (restoredAtMs > 0 && clockOk && nowMs >= restoredAtMs) {
            val awayS = (nowMs - restoredAtMs - (elapsedMs - firstElapsedMs)) / 1000.0
            restoredAtMs = 0L
            if (awayS >= BREAK_S) { rested(); save(nowMs) }
        }

        if (kmh <= MOVING_KMH || dt > SLEEP_GAP_S) {
            stillS += dt
            if (stillS >= BREAK_S && drivenS > 0) { rested(); save(nowMs) }
            return null
        }
        stillS = 0.0
        drivenS += dt
        val w = weight(if (clockOk) hour else null)
        loadMin += dt / 60 * w

        // Première alerte à la limite, puis rappel : toutes les 30 min, ou 15 min au creux de la nuit.
        val repeatS = if (w >= 3.0) 15 * 60.0 else 30 * 60.0
        val due = if (level == 0) loadMin >= limitMin else drivenS - lastAlertS >= repeatS
        var event: Event? = null
        if (due) {
            level = (level + 1).coerceAtMost(2)
            lastAlertS = drivenS
            event = Event(level, (drivenS / 60).toInt(), clockOk && (hour >= 22 || hour < 6))
        }
        publish()
        if (event != null || drivenS - lastSaveS >= 60) save(nowMs)
        return event
    }

    private fun save(nowMs: Long) {
        lastSaveS = drivenS
        prefs?.edit()?.putFloat("driven", drivenS.toFloat())?.putFloat("load", loadMin.toFloat())?.putInt("level", level)
            ?.putFloat("alertAt", lastAlertS.toFloat())?.putLong("movedAt", nowMs)?.apply()
    }

    /** « 2 h 05 », ou « 48 min ». */
    fun duration(min: Int): String = if (min < 60) "$min min" else "%d h %02d".format(min / 60, min % 60)

    /** Même durée, telle qu'elle doit être prononcée. */
    fun spoken(min: Int): String {
        val h = min / 60
        val m = min % 60
        return listOfNotNull(
            if (h > 0) "$h heure" + (if (h > 1) "s" else "") else null,
            if (m > 0 || h == 0) "$m minute" + (if (m > 1) "s" else "") else null,
        ).joinToString(" ")
    }
}
