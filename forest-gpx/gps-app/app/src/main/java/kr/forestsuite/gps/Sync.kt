package kr.forestsuite.gps

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import java.io.IOException
import java.util.concurrent.TimeUnit

/** 묶음 전송. 통신이 되면 실행, 실패하면 30초→1분→2분… 늘려 가며 다시 (앱을 꺼도 WorkManager 가 함) */
class SyncWorker(ctx: Context, params: WorkerParameters) : Worker(ctx, params) {
    override fun doWork(): Result {
        val prefs = Prefs(applicationContext)
        if (!prefs.enrolled || prefs.server.isEmpty()) return Result.success()
        val store = Store.get(applicationContext)
        return try {
            sendAll(store, prefs)
            store.setMeta("last_sync_ok", System.currentTimeMillis().toString())
            store.setMeta("last_sync_err", "")
            store.purge(System.currentTimeMillis())
            Result.success()
        } catch (e: ApiError) {
            store.setMeta("last_sync_err", e.message ?: "서버 오류")
            if (e.code == 401) { prefs.revoked = true; Result.failure() } else Result.retry()
        } catch (e: IOException) {
            store.setMeta("last_sync_err", "통신 안 됨 (나중에 다시 보냄)")
            Result.retry()
        }
    }

    companion object {
        fun sendAll(store: Store, prefs: Prefs) {
            var guard = 0
            while (guard++ < 500) {  // 여러 날 밀린 것도 2,000개씩 나눠서
                val (s, pts) = store.nextChunk(Prefs.MAX_BATCH) ?: break
                val bid = Batch.id(s.uuid, pts.first().seq, pts.last().seq)
                val r = Api.batch(prefs.server, prefs.token, Batch.json(s, pts, BuildConfig.VERSION_NAME, bid))
                if (!r.optBoolean("ok")) throw IOException("서버가 받지 않음")
                store.markSent(s.uuid, pts.first().seq, pts.last().seq)  // ACK 뒤에만 '전송 완료'
            }
            for (s in store.endsToSend()) {
                val r = Api.batch(prefs.server, prefs.token, Batch.json(s, emptyList(), BuildConfig.VERSION_NAME, Batch.endId(s.uuid)))
                if (r.optBoolean("ok")) store.markEndSent(s.uuid)
            }
        }

        fun now(ctx: Context) {
            val req = OneTimeWorkRequestBuilder<SyncWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                .build()
            WorkManager.getInstance(ctx).enqueueUniqueWork("sync", ExistingWorkPolicy.KEEP, req)
        }
    }
}
