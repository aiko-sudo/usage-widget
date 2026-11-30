package app.usagewidget;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.SystemClock;

/** Periodic refresh alarm + boot re-arm + tap-refresh entry point. */
public class TickReceiver extends BroadcastReceiver {
  public static final String ACTION_TICK = "app.usagewidget.TICK";
  public static final String ACTION_FORCE = "app.usagewidget.FORCE";

  @Override
  public void onReceive(Context ctx, Intent intent) {
    String action = intent == null || intent.getAction() == null ? "" : intent.getAction();
    boolean force = ACTION_FORCE.equals(action);
    if (Intent.ACTION_BOOT_COMPLETED.equals(action)) {
      schedule(ctx);
      return;
    }
    PendingResult pr = goAsync();
    final boolean f = force;
    new Thread(() -> {
      try {
        Refresher.refresh(ctx, f);
        schedule(ctx);
      } finally {
        pr.finish();
      }
    }).start();
  }

  public static PendingIntent pendingIntent(Context ctx, boolean force) {
    Intent i = new Intent(ctx, TickReceiver.class);
    i.setAction(force ? ACTION_FORCE : ACTION_TICK);
    return PendingIntent.getBroadcast(ctx, force ? 1 : 2, i,
        PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
  }

  public static void schedule(Context ctx) {
    AlarmManager am = (AlarmManager) ctx.getSystemService(Context.ALARM_SERVICE);
    if (am == null) return;
    long interval = Prefs.intervalMs(ctx);
    long first = SystemClock.elapsedRealtime() + interval;
    am.setInexactRepeating(AlarmManager.ELAPSED_REALTIME_WAKEUP, first, interval,
        pendingIntent(ctx, false));
  }
}
