package kr.forestsuite.gps

import android.Manifest
import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.location.Location
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.google.android.gms.location.FusedLocationProviderClient
import com.google.android.gms.location.LocationCallback
import com.google.android.gms.location.LocationRequest
import com.google.android.gms.location.LocationResult
import com.google.android.gms.location.LocationServices
import com.google.android.gms.location.Priority
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 작업 중 위치 기록 (상단 알림이 떠 있는 동안만).
 * 좌표는 폰 DB 에 먼저 저장, 30분마다(또는 종료 때) 묶어서 서버로.
 * 10시간이 지나면 자동 종료, 30분 전에 알림.
 */
class TrackingService : Service() {
    private lateinit var fused: FusedLocationProviderClient
    private val h = Handler(Looper.getMainLooper())
    private var sid: String? = null
    private var startedAt = 0L
    private var warned = false
    private var screenOn = true
    private var screenRx: BroadcastReceiver? = null

    private val cb = object : LocationCallback() {
        override fun onLocationResult(r: LocationResult) {
            val id = sid ?: return
            val st = Store.get(this@TrackingService)
            for (l: Location in r.locations) st.addPoint(id, l)
            lastFix = System.currentTimeMillis()
        }
    }

    private val tick = object : Runnable {
        override fun run() {
            val now = System.currentTimeMillis()
            if (now - startedAt >= Prefs.AUTO_STOP_MS) {
                stopWork("자동 종료(10시간)")
                notifyAutoStopped()
                return
            }
            if (!warned && now - startedAt >= Prefs.AUTO_STOP_WARN_MS) {
                warned = true
                warnSoon()
            }
            if (now - lastSyncAt >= Prefs.SYNC_EVERY_MS) {
                lastSyncAt = now
                SyncWorker.now(this@TrackingService)
            }
            if (screenOn) updateNotification()   // 화면 꺼져 있을 때는 알림 글 안 고침 (배터리)
            h.postDelayed(this, 60_000)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        fused = LocationServices.getFusedLocationProviderClient(this)
        channels(this)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopWork("작업 종료")
            return START_NOT_STICKY
        }
        val st = Store.get(this)
        val open = st.openSession()
        if (open == null) {
            // 이어 갈 세션이 없으면 (화면에서 이미 종료) 그냥 끝
            stopSelf()
            return START_NOT_STICKY
        }
        sid = open.uuid
        startedAt = open.startedAt
        warned = System.currentTimeMillis() - startedAt >= Prefs.AUTO_STOP_WARN_MS
        val n = buildNotification(open.projectName)
        if (Build.VERSION.SDK_INT >= 29) startForeground(NOTI_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION)
        else startForeground(NOTI_ID, n)
        running = true
        screenOn = getSystemService(PowerManager::class.java).isInteractive
        watchScreen()
        requestUpdates()
        h.removeCallbacks(tick)
        h.post(tick)
        return START_NOT_STICKY
    }

    @SuppressLint("MissingPermission")
    private fun requestUpdates() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            stopWork("위치 권한 없음")
            return
        }
        val ms = Prefs(this).intervalSec * 1000L
        // 좌표는 늘 5초(설정)마다 정확도 높음으로. 받는 횟수만: 화면 켜짐 = 바로, 꺼짐 = 3분씩 모아서 (배터리, 2026-12-07 측정)
        val req = LocationRequest.Builder(Priority.PRIORITY_HIGH_ACCURACY, ms)
            .setMinUpdateIntervalMillis(ms)
            .setMaxUpdateDelayMillis(if (screenOn) 0 else BATCH_SCREEN_OFF_MS)
            .setWaitForAccurateLocation(false)
            .build()
        fused.removeLocationUpdates(cb)
        fused.requestLocationUpdates(req, cb, Looper.getMainLooper())
    }

    // 화면 켜고 끌 때: 모아 받기 간격 바꾸기, 켜면 모아 둔 좌표를 바로 받고 알림도 새로
    private fun watchScreen() {
        if (screenRx != null) return
        screenRx = object : BroadcastReceiver() {
            override fun onReceive(c: Context, i: Intent) {
                val on = i.action == Intent.ACTION_SCREEN_ON
                if (on == screenOn || sid == null) return
                screenOn = on
                requestUpdates()
                if (on) { fused.flushLocations(); updateNotification() }
            }
        }
        registerReceiver(screenRx, IntentFilter().apply { addAction(Intent.ACTION_SCREEN_ON); addAction(Intent.ACTION_SCREEN_OFF) })
    }

    private fun unwatchScreen() {
        screenRx?.let { runCatching { unregisterReceiver(it) } }
        screenRx = null
    }

    private fun stopWork(reason: String) {
        val id = sid
        if (id != null) Store.get(this).endSession(id, System.currentTimeMillis(), reason)
        else Store.get(this).openSession()?.let { Store.get(this).endSession(it.uuid, System.currentTimeMillis(), reason) }
        sid = null
        fused.removeLocationUpdates(cb)
        unwatchScreen()
        h.removeCallbacks(tick)
        running = false
        SyncWorker.now(this)
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    override fun onDestroy() {
        // 시스템이 서비스를 죽였으면 세션은 열린 채로 남김 → 화면에서 '기록이 끊겼습니다' 로 알려 줌
        fused.removeLocationUpdates(cb)
        unwatchScreen()
        h.removeCallbacks(tick)
        running = false
        super.onDestroy()
    }

    private fun openApp(): PendingIntent = PendingIntent.getActivity(
        this, 0, Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
    )

    private fun buildNotification(project: String): Notification {
        val stop = PendingIntent.getService(
            this, 1, Intent(this, TrackingService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val since = SimpleDateFormat("HH:mm", Locale.KOREA).format(Date(startedAt))
        val st = Store.get(this).openSession()
        val cnt = st?.points ?: 0
        return NotificationCompat.Builder(this, CH_TRACK)
            .setSmallIcon(R.drawable.ic_notify)
            .setContentTitle("작업 기록 중 · ${project.ifEmpty { "사업 미지정" }}")
            .setContentText("$since 부터 · 위치 ${cnt}개 저장됨")
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setContentIntent(openApp())
            .addAction(0, "작업 종료", stop)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            .build()
    }

    private fun updateNotification() {
        val s = Store.get(this).openSession() ?: return
        getSystemService(NotificationManager::class.java).notify(NOTI_ID, buildNotification(s.projectName))
    }

    private fun warnSoon() = getSystemService(NotificationManager::class.java).notify(
        NOTI_WARN, NotificationCompat.Builder(this, CH_ALERT).setSmallIcon(R.drawable.ic_notify)
            .setContentTitle("30분 뒤 작업 기록이 자동으로 끝납니다")
            .setContentText("계속 일하면 끝난 뒤 앱에서 '작업 시작'을 다시 누르세요")
            .setContentIntent(openApp()).setAutoCancel(true).build()
    )

    private fun notifyAutoStopped() = getSystemService(NotificationManager::class.java).notify(
        NOTI_WARN, NotificationCompat.Builder(this, CH_ALERT).setSmallIcon(R.drawable.ic_notify)
            .setContentTitle("작업 기록을 자동으로 끝냈습니다 (10시간)")
            .setContentText("계속 일하면 앱에서 '작업 시작'을 다시 누르세요")
            .setContentIntent(openApp()).setAutoCancel(true).build()
    )

    companion object {
        const val ACTION_STOP = "kr.forestsuite.gps.STOP"
        const val CH_TRACK = "track"
        const val CH_ALERT = "alert"
        const val NOTI_ID = 1
        const val NOTI_WARN = 2
        const val BATCH_SCREEN_OFF_MS = 3 * 60_000L
        @Volatile var running = false
        @Volatile var lastFix = 0L
        @Volatile private var lastSyncAt = 0L

        fun channels(ctx: Context) {
            val nm = ctx.getSystemService(NotificationManager::class.java)
            nm.createNotificationChannel(NotificationChannel(CH_TRACK, "작업 기록 중", NotificationManager.IMPORTANCE_LOW))
            nm.createNotificationChannel(NotificationChannel(CH_ALERT, "작업 기록 알림", NotificationManager.IMPORTANCE_HIGH))
        }

        fun start(ctx: Context) {
            lastSyncAt = System.currentTimeMillis()
            ContextCompat.startForegroundService(ctx, Intent(ctx, TrackingService::class.java))
        }

        fun stop(ctx: Context) {
            if (running) ctx.startService(Intent(ctx, TrackingService::class.java).setAction(ACTION_STOP))
            else {
                val st = Store.get(ctx)
                st.openSession()?.let { st.endSession(it.uuid, System.currentTimeMillis(), "작업 종료") }
                SyncWorker.now(ctx)
            }
        }
    }
}
