package `in`.raju.raju

import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "raju/android").setMethodCallHandler { call, result ->
            if (call.method != "installedApk") {
                result.notImplemented()
            } else if (!applicationInfo.splitSourceDirs.isNullOrEmpty()) {
                result.error("SPLIT_APK", "Share a universal Raju APK", null)
            } else {
                result.success(applicationInfo.sourceDir)
            }
        }
    }
}
