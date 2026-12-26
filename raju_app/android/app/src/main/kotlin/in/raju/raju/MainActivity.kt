package `in`.raju.raju

import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "raju/android").setMethodCallHandler { call, result ->
            when (call.method) {
                "installedApk" -> if (applicationInfo.splitSourceDirs.isNullOrEmpty()) {
                    result.success(applicationInfo.sourceDir)
                } else {
                    result.error("SPLIT_APK", "Share a universal Raju APK", null)
                }
                "dial" -> {
                    val phone = call.argument<String>("phone")
                    if (phone == null || !phone.startsWith("+") || phone.length !in 9..16 ||
                        phone.drop(1).any { it !in '0'..'9' }) {
                        result.error("INVALID_NUMBER", "A family phone number is required", null)
                    } else {
                        try {
                            startActivity(Intent(Intent.ACTION_DIAL, Uri.fromParts("tel", phone, null)))
                            result.success(null)
                        } catch (_: ActivityNotFoundException) {
                            result.error("NO_DIALER", "No phone app is available", null)
                        }
                    }
                }
                else -> result.notImplemented()
            }
        }
    }
}
