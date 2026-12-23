package fr.p308.lanceur

import android.app.Application
import fr.p308.lanceur.drive.Chrono
import fr.p308.lanceur.drive.TripLog
import fr.p308.lanceur.vehicle.CrankWatch
import fr.p308.lanceur.maintenance.Fuel
import fr.p308.lanceur.maintenance.Maintenance
import fr.p308.lanceur.vehicle.GpsMonitor
import fr.p308.lanceur.vehicle.Vehicle

class App : Application() {
    override fun onCreate() {
        super.onCreate()
        // En tout premier : un plantage pendant le démarrage est lui aussi enregistré (v0.20).
        fr.p308.lanceur.backup.CrashLog.install(this)
        UiPrefs.init(this)
        Vehicle.init(this)
        Maintenance.init(this)
        Fuel.init(this)
        fr.p308.lanceur.drive.TankGauge.init(this)
        Chrono.init(this)
        fr.p308.lanceur.drive.PowerRun.init(this)
        fr.p308.lanceur.drive.Vigilance.init(this)
        GpsMonitor.init(this)
        // Après Vehicle.init : le mode démo est déjà connu, le trajet en cours peut être repris.
        TripLog.init(this)
        CrankWatch.init(this)
        fr.p308.lanceur.vehicle.GearCalib.init(this)
        fr.p308.lanceur.vehicle.Warmup.init(this)
        fr.p308.lanceur.vehicle.ObdLog.init(this)
        fr.p308.lanceur.maintenance.History.init(this)
        fr.p308.lanceur.vehicle.FapRegen.init(this)
        fr.p308.lanceur.vehicle.FapEcu.init(this)
        fr.p308.lanceur.sound.SoundPrefs.init(this)
        fr.p308.lanceur.optim.Optim.init(this)
        fr.p308.lanceur.vehicle.OutsideTemp.init(this)
    }
}
