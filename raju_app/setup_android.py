"""Generate Flutter's Android wrapper and apply Raju's Android settings once."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
ANDROID = ROOT / "android"

if ANDROID.exists():
    raise SystemExit("android/ already exists. The existing wrapper was kept.")
if not shutil.which("flutter"):
    raise SystemExit("Flutter SDK is required. Install Flutter and put flutter on PATH.")

with tempfile.TemporaryDirectory() as build:
    project = Path(build) / "raju"
    subprocess.run(
        ["flutter", "create", "--no-pub", "--platforms=android", "--org", "in.raju", str(project)],
        check=True,
    )
    android = project / "android"
    (android / "local.properties").unlink(missing_ok=True)
    wrapper = android / "gradle/wrapper/gradle-wrapper.properties"
    distribution = wrapper.read_text()
    if "distributionSha256Sum=" not in distribution and "services.gradle.org/distributions/gradle-9.5.0-all.zip" in distribution:
        distribution = distribution.replace(
            "services.gradle.org/distributions/gradle-9.5.0-all.zip",
            "downloads.gradle.org/distributions/gradle-9.5.0-bin.zip",
        ).rstrip() + (
            "\ndistributionSha256Sum=553c78f50dafcd54d65b9a444649057857469edf836431389695608536d6b746\n"
        )
    wrapper.write_text(distribution)
    manifest = android / "app/src/main/AndroidManifest.xml"
    xml = manifest.read_text().replace('android:label="raju"', 'android:label="Raju"')
    xml = xml.replace('android:icon="@mipmap/ic_launcher">', """android:icon="@mipmap/raju_launcher"
        android:roundIcon="@mipmap/raju_launcher">
        <meta-data
            android:name="com.google.firebase.messaging.default_notification_icon"
            android:resource="@drawable/raju_notification" />""")
    xml = xml.replace("    <application", """    <uses-permission android:name="android.permission.INTERNET"/>
    <uses-permission android:name="android.permission.RECORD_AUDIO"/>
    <uses-permission android:name="android.permission.POST_NOTIFICATIONS"/>
    <application
        android:allowBackup="false" """.rstrip(), 1)
    xml = xml.replace("    <queries>", """    <queries>
        <intent>
            <action android:name="android.intent.action.TTS_SERVICE" />
        </intent>""", 1)
    manifest.write_text(xml)
    debug_manifest = android / "app/src/debug/AndroidManifest.xml"
    debug_manifest.write_text(debug_manifest.read_text().replace("</manifest>", '    <application android:usesCleartextTraffic="true"/>\n</manifest>'))
    activity = next(android.glob("app/src/main/kotlin/**/MainActivity.kt"))
    package = activity.read_text().splitlines()[0]
    activity.write_text(package + """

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
""")
    settings = android / "settings.gradle.kts"
    settings.write_text(settings.read_text().replace(
        '    id("dev.flutter.flutter-plugin-loader")',
        '    id("com.google.gms.google-services") version "4.4.4" apply false\n'
        '    id("dev.flutter.flutter-plugin-loader")',
        1,
    ))
    gradle = android / "app/build.gradle.kts"
    config = gradle.read_text()
    config = re.sub(r"minSdk\s*=\s*flutter.minSdkVersion", "minSdk = 23", config)
    config = 'import java.util.Properties\n\n' + config.replace(
        "android {",
        """if (file("google-services.json").isFile) {
    apply(plugin = "com.google.gms.google-services")
}
val signingFile = rootProject.file("key.properties")
val signingValues = Properties()
if (signingFile.isFile) signingFile.inputStream().use { signingValues.load(it) }

android {
    sourceSets.getByName("main").res.srcDir("../../android_branding")
    signingConfigs {
        if (signingFile.isFile) {
            create("pilot") {
                keyAlias = signingValues.getProperty("keyAlias")
                keyPassword = signingValues.getProperty("keyPassword")
                storeFile = file(signingValues.getProperty("storeFile"))
                storePassword = signingValues.getProperty("storePassword")
            }
        }
    }""", 1,
    ).replace('signingConfig = signingConfigs.getByName("debug")',
              'signingConfig = signingConfigs.findByName("pilot")')
    gradle.write_text(config)
    shutil.copytree(android, ANDROID)

print("Android wrapper ready. Run flutter pub get in raju_app.")
