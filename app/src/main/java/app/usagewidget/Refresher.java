package app.usagewidget;

import android.appwidget.AppWidgetManager;
import android.content.ComponentName;
import android.content.Context;

import java.util.concurrent.atomic.AtomicBoolean;

/** Fetch + render + persist, shared by widget updates, alarms and tap refresh. */
public final class Refresher {
  private static final AtomicBoolean IN_FLIGHT = new AtomicBoolean(false);

  private Refresher() {}

  /** @param force bypass the 60s throttle (tap refresh). */
  public static void refresh(Context ctx, boolean force) {
    if (!IN_FLIGHT.compareAndSet(false, true)) return;
    try {
      long now = System.currentTimeMillis();
      long lastTry = Prefs.getLong(ctx, "last_try_ts", 0L);
      if (!force && now - lastTry < 60_000L) return;
      Prefs.putLong(ctx, "last_try_ts", now);

      UsageFetcher.Snap snap = tryFetch(Prefs.serverUrl(ctx), Prefs.token(ctx));
      if (snap == null || (!snap.glm.ok && !snap.codex.ok && !snap.nb.ok)) {
        String backup = Prefs.backupUrl(ctx);
        if (!backup.isEmpty()) {
          UsageFetcher.Snap s2 = tryFetch(backup, Prefs.token(ctx));
          if (s2 != null && (s2.glm.ok || s2.codex.ok || s2.nb.ok)) snap = s2;
        }
      }

      boolean anyOk = snap != null && (snap.glm.ok || snap.codex.ok);
      if (anyOk) {
        if (snap.glm.ok) Prefs.put(ctx, "last_glm", snap.glm.encode());
        if (snap.codex.ok) Prefs.put(ctx, "last_codex", snap.codex.encode());
        if (snap.agy.ok) Prefs.put(ctx, "last_agy", snap.agy.encode());
        if (snap.nb.ok) Prefs.put(ctx, "last_nb", snap.nb.encode());
        Prefs.putLong(ctx, "last_ok_ts", now);
      }

      pushViews(ctx, snap);
    } finally {
      IN_FLIGHT.set(false);
    }
  }

  private static UsageFetcher.Snap tryFetch(String url, String token) {
    if (url == null || url.isEmpty()) return null;
    try {
      return UsageFetcher.fetch(url, token);
    } catch (Exception e) {
      UsageFetcher.Snap s = new UsageFetcher.Snap();
      s.error = e.getMessage() == null ? "error" : e.getMessage();
      s.glm.error = s.error;
      s.codex.error = s.error;
      s.nb.error = s.error;
      return s;
    }
  }

  public static void pushViews(Context ctx, UsageFetcher.Snap snap) {
    AppWidgetManager mgr = AppWidgetManager.getInstance(ctx);
    int[] ids = mgr.getAppWidgetIds(new ComponentName(ctx, UsageWidgetProvider.class));
    if (ids == null || ids.length == 0) return;
    mgr.updateAppWidget(ids, WidgetViews.build(ctx, snap));
  }
}
