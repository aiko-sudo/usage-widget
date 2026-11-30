package app.usagewidget;

import android.app.Activity;
import android.graphics.Color;
import android.graphics.Typeface;
import android.os.Bundle;
import android.view.Gravity;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Minimal settings: endpoint URLs, token, refresh interval. */
public class SettingsActivity extends Activity {
  @Override
  protected void onCreate(Bundle savedInstanceState) {
    super.onCreate(savedInstanceState);

    LinearLayout root = new LinearLayout(this);
    root.setOrientation(LinearLayout.VERTICAL);
    root.setBackgroundColor(Color.parseColor("#141414"));
    int pad = (int) (16 * getResources().getDisplayMetrics().density);
    root.setPadding(pad, pad, pad, pad);

    TextView title = new TextView(this);
    title.setText("Usage Widget");
    title.setTextSize(20);
    title.setTypeface(null, Typeface.BOLD);
    title.setTextColor(Color.WHITE);
    root.addView(title, vp(0, pad / 2));

    EditText url = field(root, "Primary URL (home LAN)",
        Prefs.get(this).getString("server_url", BuildConfig.SERVER_DEFAULT));
    EditText backup = field(root, "Backup URL (optional remote)",
        Prefs.get(this).getString("backup_url", BuildConfig.BACKUP_DEFAULT));
    EditText token = field(root, "Token",
        Prefs.get(this).getString("token", BuildConfig.TOKEN_DEFAULT));

    long interval = Prefs.getLong(this, "interval_min", 15L);
    EditText itv = field(root, "Refresh interval (minutes, min 5)",
        String.valueOf(interval));

    android.os.PowerManager pm = getSystemService(android.os.PowerManager.class);
    boolean ignoring = pm != null && pm.isIgnoringBatteryOptimizations(getPackageName());
    Button batt = new Button(this);
    batt.setText(ignoring
        ? "Battery optimization: exempted (auto refresh OK)"
        : "Battery optimization ON — tap to allow background refresh");
    if (!ignoring) {
      batt.setOnClickListener(v -> startActivity(new android.content.Intent(
          android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
          android.net.Uri.parse("package:" + getPackageName()))));
    }
    root.addView(batt, vp(0, 0));

    Button save = new Button(this);
    save.setText("Save & Refresh");
    save.setOnClickListener(v -> {
      Prefs.put(this, "server_url", url.getText().toString().trim());
      Prefs.put(this, "backup_url", backup.getText().toString().trim());
      Prefs.put(this, "token", token.getText().toString().trim());
      try {
        long m = Long.parseLong(itv.getText().toString().trim());
        Prefs.putLong(this, "interval_min", Math.max(5, m));
      } catch (Exception ignored) {
      }
      TickReceiver.schedule(this);
      new Thread(() -> Refresher.refresh(this, true)).start();
      finish();
    });
    root.addView(save, vp(0, pad));

    setContentView(root);
  }

  private EditText field(LinearLayout root, String label, String value) {
    TextView l = new TextView(this);
    l.setText(label);
    l.setTextSize(12);
    l.setTextColor(Color.parseColor("#9AA0A6"));
    root.addView(l, vp(0, 6));
    EditText e = new EditText(this);
    e.setText(value == null ? "" : value);
    e.setTextSize(13);
    e.setTextColor(Color.WHITE);
    e.setSingleLine(true);
    root.addView(e, vp(ViewGroup.LayoutParams.MATCH_PARENT, 2));
    return e;
  }

  private LinearLayout.LayoutParams vp(int w, int topMargin) {
    LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
        w == 0 ? ViewGroup.LayoutParams.WRAP_CONTENT : w, ViewGroup.LayoutParams.WRAP_CONTENT);
    lp.topMargin = topMargin;
    lp.gravity = Gravity.START;
    return lp;
  }
}
