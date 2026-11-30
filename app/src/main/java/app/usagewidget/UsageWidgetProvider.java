package app.usagewidget;

import android.appwidget.AppWidgetProvider;
import android.content.Context;

/** Widget entry point: system updates trigger a throttled refresh. */
public class UsageWidgetProvider extends AppWidgetProvider {
  @Override
  public void onUpdate(Context context, android.appwidget.AppWidgetManager mgr, int[] ids) {
    super.onUpdate(context, mgr, ids);
    TickReceiver.schedule(context);
    new Thread(() -> Refresher.refresh(context, false)).start();
  }

  @Override
  public void onEnabled(Context context) {
    TickReceiver.schedule(context);
  }

  @Override
  public void onDisabled(Context context) {
    android.app.AlarmManager am =
        (android.app.AlarmManager) context.getSystemService(Context.ALARM_SERVICE);
    if (am != null) am.cancel(TickReceiver.pendingIntent(context, false));
  }
}
