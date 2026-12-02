"""
Compila el APK firmado con el keystore fijo del proyecto y lo publica
directamente en GitHub Releases (sin depender de GitHub Actions ni LocalSend).

Uso:
    python publicar_actualizacion.py
    python publicar_actualizacion.py --skip-build --build-number 200
"""
import argparse
import glob
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

REPO_OWNER = "obsecuente"
REPO_NAME = "preventista"
DEFAULT_VERSION = "2.1.2"
KEYSTORE_REL = os.path.join(".github", "keystore", "preventista.jks")
KEYSTORE_PASS = "preventista2026"
KEY_ALIAS = "upload"


def get_github_token() -> str:
    env_tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if env_tok:
        return env_tok.strip()
    proc = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        text=True,
        capture_output=True,
    )
    for line in proc.stdout.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError(
        "No se encontró credencial de GitHub (ni GITHUB_TOKEN ni git credential)."
    )


def github_api(url: str, token: str, method: str = "GET", payload=None, content_type="application/json"):
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "PreventistaPublisher/2.0",
    }
    data = None
    if payload is not None:
        if isinstance(payload, (dict, list)):
            data = json.dumps(payload).encode("utf-8")
        else:
            data = payload
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=300) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


PDF_INTENT_FILTERS = """            <!-- Receptor nativo para "Compartir PDF -> App Preventa" -->
            <intent-filter>
                <action android:name="android.intent.action.SEND" />
                <category android:name="android.intent.category.DEFAULT" />
                <data android:mimeType="application/pdf" />
            </intent-filter>
            <intent-filter>
                <action android:name="android.intent.action.SEND_MULTIPLE" />
                <category android:name="android.intent.category.DEFAULT" />
                <data android:mimeType="application/pdf" />
            </intent-filter>
            <intent-filter>
                <action android:name="android.intent.action.SEND" />
                <category android:name="android.intent.category.DEFAULT" />
                <data android:mimeType="application/octet-stream" />
            </intent-filter>
            <intent-filter>
                <action android:name="android.intent.action.VIEW" />
                <category android:name="android.intent.category.DEFAULT" />
                <category android:name="android.intent.category.BROWSABLE" />
                <data android:scheme="content" android:mimeType="application/pdf" />
                <data android:scheme="file" android:mimeType="application/pdf" />
            </intent-filter>
        </activity>"""

PATCHED_MAIN_ACTIVITY_KT = """package {{ cookiecutter.org_name_2 }}.{{ cookiecutter.package_name }}

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.inputmethod.InputMethodManager
import io.flutter.embedding.android.FlutterActivity
import java.io.File
import java.io.FileOutputStream

class MainActivity : FlutterActivity() {
    private val mainHandler = Handler(Looper.getMainLooper())
    private val returnPollRunnable = object : Runnable {
        override fun run() {
            try {
                val dataDir = File(applicationContext.filesDir, "data")
                val retFlag = File(dataDir, ".return_to_sender")
                if (retFlag.exists()) {
                    try { retFlag.delete() } catch (_: Exception) {}
                    try { File(dataDir, ".came_from_share").delete() } catch (_: Exception) {}
                    moveTaskToBack(true)
                    return
                }
            } catch (_: Exception) {
            }
            mainHandler.postDelayed(this, 220L)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        handleIncomingIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIncomingIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        mainHandler.removeCallbacks(returnPollRunnable)
        mainHandler.postDelayed(returnPollRunnable, 220L)
    }

    override fun onPause() {
        mainHandler.removeCallbacks(returnPollRunnable)
        super.onPause()
    }

    override fun onDestroy() {
        mainHandler.removeCallbacks(returnPollRunnable)
        super.onDestroy()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) {
            reopenKeyboardIfEditing()
        }
    }

    private fun reopenKeyboardIfEditing() {
        try {
            val flagFile = File(applicationContext.filesDir, "data/.ime_active")
            if (!flagFile.exists()) return
            val imm = getSystemService(Context.INPUT_METHOD_SERVICE) as? InputMethodManager ?: return
            for (delay in longArrayOf(150L, 380L)) {
                window?.decorView?.postDelayed({
                    try {
                        if (!flagFile.exists()) return@postDelayed
                        val targetView = currentFocus ?: window?.decorView
                        targetView?.requestFocus()
                        if (targetView != null) {
                            imm.showSoftInput(targetView, InputMethodManager.SHOW_IMPLICIT)
                        }
                    } catch (_: Exception) {
                    }
                }, delay)
            }
        } catch (_: Exception) {
        }
    }

    private fun handleIncomingIntent(intent: Intent?) {
        if (intent == null) return
        val action = intent.action ?: return
        val uris = mutableListOf<Uri>()

        when (action) {
            Intent.ACTION_SEND -> {
                getUriExtra(intent, Intent.EXTRA_STREAM)?.let { uris.add(it) }
                if (uris.isEmpty()) {
                    intent.clipData?.let { clip ->
                        if (clip.itemCount > 0) clip.getItemAt(0).uri?.let { uris.add(it) }
                    }
                }
            }
            Intent.ACTION_SEND_MULTIPLE -> {
                getUriListExtra(intent, Intent.EXTRA_STREAM)?.let { uris.addAll(it) }
                if (uris.isEmpty()) {
                    intent.clipData?.let { clip ->
                        for (i in 0 until clip.itemCount) {
                            clip.getItemAt(i).uri?.let { uris.add(it) }
                        }
                    }
                }
            }
            Intent.ACTION_VIEW -> {
                intent.data?.let { uris.add(it) }
            }
        }

        if (uris.isEmpty()) return

        val dataDir = File(applicationContext.filesDir, "data")
        if (!dataDir.exists()) dataDir.mkdirs()
        try { File(dataDir, ".return_to_sender").delete() } catch (_: Exception) {}
        try { File(dataDir, ".came_from_share").writeText("1") } catch (_: Exception) {}

        val sharedDir = File(dataDir, "shared_pdfs")
        if (!sharedDir.exists()) sharedDir.mkdirs()

        val ts = System.currentTimeMillis()
        uris.forEachIndexed { idx, uri ->
            saveIfPdf(uri, sharedDir, "shared_${ts}_${idx}")
        }

        intent.action = ""
    }

    @Suppress("DEPRECATION")
    private fun getUriExtra(intent: Intent, name: String): Uri? {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            intent.getParcelableExtra(name, Uri::class.java)
        } else {
            intent.getParcelableExtra(name)
        }
    }

    @Suppress("DEPRECATION")
    private fun getUriListExtra(intent: Intent, name: String): ArrayList<Uri>? {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            intent.getParcelableArrayListExtra(name, Uri::class.java)
        } else {
            intent.getParcelableArrayListExtra(name)
        }
    }

    private fun saveIfPdf(uri: Uri, sharedDir: File, baseName: String) {
        try {
            val mime = contentResolver.getType(uri)?.lowercase() ?: ""
            val uriStr = uri.toString().lowercase()
            contentResolver.openInputStream(uri)?.use { input ->
                val tmpFile = File(sharedDir, "$baseName.tmp")
                val header = ByteArray(5)
                val firstRead = input.read(header)
                if (firstRead <= 0) return

                val isPdfHeader = firstRead >= 4 &&
                    header[0] == '%'.code.toByte() &&
                    header[1] == 'P'.code.toByte() &&
                    header[2] == 'D'.code.toByte() &&
                    header[3] == 'F'.code.toByte()

                if (!isPdfHeader && !mime.contains("pdf") && !uriStr.contains(".pdf")) {
                    return
                }

                FileOutputStream(tmpFile).use { out ->
                    out.write(header, 0, firstRead)
                    input.copyTo(out)
                }
                val finalFile = File(sharedDir, "$baseName.pdf")
                if (!tmpFile.renameTo(finalFile)) {
                    tmpFile.copyTo(finalFile, overwrite = true)
                    tmpFile.delete()
                }
            }
        } catch (_: Exception) {
        }
    }
}
"""


def prepare_patched_template(root_dir: str) -> str:
    """Prepara una copia del template oficial de Flet con soporte nativo para Compartir PDF en Android."""
    import flet.version
    from flet_cli.utils.template_cache import get_cached_template_zip
    from flet_cli.commands.build_base import DEFAULT_TEMPLATE_URL

    flet_ver = flet.version.flet_version
    template_zip = get_cached_template_zip(DEFAULT_TEMPLATE_URL.format(version=flet_ver), flet_ver)

    patched_root = os.path.join(root_dir, "build", "_patched_template")
    if os.path.exists(patched_root):
        shutil.rmtree(patched_root, ignore_errors=True)
    os.makedirs(patched_root, exist_ok=True)

    with zipfile.ZipFile(template_zip, "r") as z:
        z.extractall(patched_root)

    template_dir = os.path.join(patched_root, "build")
    manifest_path = os.path.join(
        template_dir, "{{cookiecutter.out_dir}}", "android", "app", "src", "main", "AndroidManifest.xml"
    )
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest_txt = f.read()
    manifest_changed = False
    if 'android:launchMode="singleTop"' in manifest_txt:
        manifest_txt = manifest_txt.replace('android:launchMode="singleTop"', 'android:launchMode="singleTask"', 1)
        manifest_changed = True
    if "android.intent.action.SEND" not in manifest_txt:
        if "        </activity>" not in manifest_txt:
            raise RuntimeError("No se encontró </activity> en AndroidManifest.xml del template.")
        manifest_txt = manifest_txt.replace("        </activity>", PDF_INTENT_FILTERS, 1)
        manifest_changed = True
    if manifest_changed:
        with open(manifest_path, "w", encoding="utf-8") as f:
            f.write(manifest_txt)

    main_kt_path = os.path.join(
        template_dir,
        "{{cookiecutter.out_dir}}",
        "android",
        "app",
        "src",
        "main",
        "kotlin",
        "{{ cookiecutter.kotlin_dir }}",
        "MainActivity.kt",
    )
    with open(main_kt_path, "w", encoding="utf-8") as f:
        f.write(PATCHED_MAIN_ACTIVITY_KT)

    return template_dir


def ensure_clean_site_packages(root_dir: str):
    """
    Evita reutilizar site-packages con ACL restringidos de sesiones previas en Windows
    y parchea Python 3.14 tempfile.mkdtemp() para heredar permisos estándar (0o777).
    """
    sp_dir = os.path.join(root_dir, "build", "site-packages")
    if os.path.exists(sp_dir):
        try:
            shutil.rmtree(sp_dir)
        except Exception:
            tmp_dst = os.path.join(tempfile.gettempdir(), f"old_sp_{int(time.time())}")
            os.rename(sp_dir, tmp_dst)
            shutil.rmtree(tmp_dst, ignore_errors=True)
        print("Limpiado build/site-packages previo para instalación fresca.")

    for old_apk in glob.glob(os.path.join(root_dir, "build", "apk", "*.apk")):
        try:
            os.remove(old_apk)
        except Exception:
            pass

    flutter_app_dir = os.path.join(root_dir, "build", "flutter", "app")
    if os.path.exists(flutter_app_dir):
        shutil.rmtree(flutter_app_dir, ignore_errors=True)

    for stamp_name in ("package", "template-1", "template-2"):
        stamp_path = os.path.join(root_dir, "build", ".hash", stamp_name)
        if os.path.exists(stamp_path):
            try:
                os.remove(stamp_path)
            except Exception:
                pass

    for tf_py in glob.glob(
        os.path.join(root_dir, "build", "flutter", "build", "build_python_*", "python", "Lib", "tempfile.py")
    ):
        try:
            with open(tf_py, "r", encoding="utf-8") as f:
                src = f.read()
            if "_os.mkdir(file, 0o700)" in src:
                src = src.replace("_os.mkdir(file, 0o700)", "_os.mkdir(file, 0o777)")
                with open(tf_py, "w", encoding="utf-8") as f:
                    f.write(src)
                for pyc in glob.glob(os.path.join(os.path.dirname(tf_py), "__pycache__", "tempfile*.pyc")):
                    try:
                        os.remove(pyc)
                    except Exception:
                        pass
                print("Parcheado tempfile.py (0o700 -> 0o777) en:", tf_py)
        except Exception as ex:
            print("Aviso al parchar tempfile.py:", ex)


def verify_apk_integrity(apk_path: str):
    """
    Inspecciona el APK final generado (assets/sitepackages.zip y assets/app.zip) para
    garantizar que todas las dependencias y módulos críticos estén empaquetados y legibles.
    """
    if not os.path.exists(apk_path):
        raise FileNotFoundError(f"APK no encontrado para verificar: {apk_path}")

    with zipfile.ZipFile(apk_path, "r") as zf:
        apk_entries = set(zf.namelist())
        required_top = (
            "assets/app.zip",
            "assets/sitepackages.zip",
            "assets/stdlib.zip",
            "lib/arm64-v8a/libpython3.14.so",
            "lib/arm64-v8a/libdart_bridge.so",
        )
        missing_top = [m for m in required_top if m not in apk_entries]
        if missing_top:
            raise RuntimeError(f"APK inválido: faltan archivos base {missing_top}")

        with zipfile.ZipFile(io.BytesIO(zf.read("assets/sitepackages.zip")), "r") as sz:
            sp_entries = set(sz.namelist())
            required_sp = (
                "certifi/__init__.pyc",
                "certifi/cacert.pem",
                "flet/__init__.pyc",
                "pypdf/__init__.pyc",
                "httpx/__init__.pyc",
                "anyio/__init__.pyc",
            )
            missing_sp = [m for m in required_sp if m not in sp_entries]
            if missing_sp:
                raise RuntimeError(
                    f"APK inválido: faltan dependencias en assets/sitepackages.zip: {missing_sp} "
                    f"(total archivos: {len(sp_entries)})"
                )
            if len(sp_entries) < 150:
                raise RuntimeError(
                    f"APK sospechoso: assets/sitepackages.zip solo contiene {len(sp_entries)} archivos."
                )

        with zipfile.ZipFile(io.BytesIO(zf.read("assets/app.zip")), "r") as az:
            app_entries = set(az.namelist())
            required_app = (
                "main.pyc",
                "domain/pdf_parser.pyc",
                "domain/route_optimizer.pyc",
                "data/database.pyc",
                "data/client_repository.pyc",
                "presentation/day_view.pyc",
                "presentation/history_view.pyc",
                "presentation/client_card.pyc",
                "presentation/updater.pyc",
            )
            missing_app = [m for m in required_app if m not in app_entries]
            if missing_app:
                raise RuntimeError(f"APK inválido: faltan módulos en assets/app.zip: {missing_app}")
            upd_bytes = az.read("presentation/updater.pyc")
            dv_bytes = az.read("presentation/day_view.pyc")
            repo_bytes = az.read("data/client_repository.pyc")
            if b"2.1.2" not in upd_bytes:
                raise RuntimeError("assets/app.zip contiene un updater.pyc desactualizado (no tiene 2.1.2).")
            if b"open_pdf_batch_dialog" not in dv_bytes:
                raise RuntimeError("assets/app.zip contiene un day_view.pyc desactualizado.")
            if b"Volver a Patagonia" in dv_bytes:
                raise RuntimeError("assets/app.zip todavía contiene el switch 'Volver a Patagonia'.")
            if b"get_resumen_mensual_por_ganancia" not in repo_bytes:
                raise RuntimeError("assets/app.zip no contiene get_resumen_mensual_por_ganancia.")

    root_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(apk_path))))
    built_manifest = os.path.join(root_dir, "build", "flutter", "android", "app", "src", "main", "AndroidManifest.xml")
    if os.path.exists(built_manifest):
        with open(built_manifest, "r", encoding="utf-8") as mf:
            mtxt = mf.read()
        if "singleTask" not in mtxt or "android.intent.action.SEND" not in mtxt:
            raise RuntimeError("AndroidManifest.xml compilado no contiene singleTask o ACTION_SEND.")
    kt_matches = glob.glob(
        os.path.join(root_dir, "build", "flutter", "android", "app", "src", "main", "kotlin", "**", "MainActivity.kt"),
        recursive=True,
    )
    if kt_matches:
        with open(kt_matches[0], "r", encoding="utf-8") as kf:
            ktxt = kf.read()
        if "moveTaskToBack(true)" not in ktxt:
            raise RuntimeError("MainActivity.kt compilado no contiene auto-retorno moveTaskToBack(true).")

    print(
        f"Verificación de integridad APK OK: sitepackages.zip ({len(sp_entries)} archivos: "
        f"certifi, flet, pypdf, httpx, anyio), app.zip ({len(app_entries)} archivos, route_optimizer OK), "
        f"singleTask + moveTaskToBack verificados."
    )


def build_signed_apk(root_dir: str, version: str, build_number: int) -> str:
    keystore_path = os.path.abspath(os.path.join(root_dir, KEYSTORE_REL))
    if not os.path.exists(keystore_path):
        raise FileNotFoundError(f"No se encontró el keystore en {keystore_path}")

    ensure_clean_site_packages(root_dir)
    patched_template_dir = prepare_patched_template(root_dir)

    env = os.environ.copy()
    local_sdk = os.path.join(env.get("LOCALAPPDATA", ""), "Android", "Sdk")
    if not env.get("ANDROID_HOME") and os.path.isdir(local_sdk):
        env["ANDROID_HOME"] = local_sdk

    cmd = [
        "flet",
        "build",
        "apk",
        "--yes",
        "--no-rich-output",
        "--template",
        patched_template_dir,
        "--exclude",
        ".git",
        ".github",
        ".gitignore",
        "preventa.db",
        "preventa.db.backup",
        "test_db.py",
        "publicar_actualizacion.py",
        "--org",
        "com.brokicode",
        "--product",
        "App Preventa",
        "--build-version",
        version,
        "--build-number",
        str(build_number),
        "--android-signing-key-store",
        keystore_path,
        "--android-signing-key-store-password",
        KEYSTORE_PASS,
        "--android-signing-key-password",
        KEYSTORE_PASS,
        "--android-signing-key-alias",
        KEY_ALIAS,
    ]
    print("Ejecutando:", " ".join(cmd))
    subprocess.run(cmd, cwd=root_dir, env=env, check=True)
    apk_path = find_and_normalize_apk(root_dir)
    verify_apk_integrity(apk_path)
    return apk_path


def find_and_normalize_apk(root_dir: str) -> str:
    apk_dir = os.path.join(root_dir, "build", "apk")
    apks = sorted(glob.glob(os.path.join(apk_dir, "*.apk")), key=os.path.getmtime, reverse=True)
    if not apks:
        raise FileNotFoundError(f"No se encontró ningún APK en {apk_dir}")
    target = os.path.join(apk_dir, "app-release.apk")
    if os.path.abspath(apks[0]) != os.path.abspath(target):
        shutil.copy2(apks[0], target)
    return target


def publish_release(apk_path: str, tag_name: str, release_name: str, token: str):
    base_api = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}"

    # Verificar si ya existe un release con ese tag
    release = None
    try:
        release = github_api(f"{base_api}/releases/tags/{urllib.parse.quote(tag_name)}", token)
        print(f"Release existente encontrado para {tag_name} (id={release['id']}).")
    except urllib.error.HTTPError as ex:
        if ex.code != 404:
            raise

    if release is None:
        release = github_api(
            f"{base_api}/releases",
            token,
            method="POST",
            payload={
                "tag_name": tag_name,
                "target_commitish": "main",
                "name": release_name,
                "body": (
                    "Compilación firmada con keystore fijo (actualizable encima sin perder datos).\n"
                    "Descargá e instalá `app-release.apk` directamente desde la app o desde este release."
                ),
                "draft": False,
                "prerelease": False,
                "make_latest": "true",
            },
        )
        print(f"Release creado: {release.get('html_url')}")
    versioned_asset_name = f"preventista-{tag_name}.apk"
    target_names = [versioned_asset_name, "app-release.apk"]

    for asset in release.get("assets", []):
        if asset.get("name") in target_names:
            github_api(f"{base_api}/releases/assets/{asset['id']}", token, method="DELETE")
            print(f"Asset anterior eliminado: {asset.get('name')}")

    print(f"Subiendo {apk_path} ({os.path.getsize(apk_path) / (1024*1024):.1f} MB) como {target_names}...")
    with open(apk_path, "rb") as f:
        apk_bytes = f.read()

    base_upload = release["upload_url"].split("{")[0]
    urls_subidos = {}
    for asset_name in target_names:
        uploaded = github_api(
            f"{base_upload}?name={urllib.parse.quote(asset_name)}",
            token,
            method="POST",
            payload=apk_bytes,
            content_type="application/vnd.android.package-archive",
        )
        urls_subidos[asset_name] = uploaded.get("browser_download_url")

    print("APK publicado con éxito:")
    print("  Descarga directa (única sin caché):", urls_subidos.get(versioned_asset_name))
    print("  Descarga directa (compat):", urls_subidos.get("app-release.apk"))
    print("  Release URL:", release.get("html_url"))


def main():
    parser = argparse.ArgumentParser(description="Compilar y publicar APK en GitHub Releases.")
    parser.add_argument("--version", default=DEFAULT_VERSION, help="Versión base (ej: 2.0.0)")
    parser.add_argument("--build-number", type=int, default=int(time.strftime("%y%m%d%H")), help="Build number incremental")
    parser.add_argument("--skip-build", action="store_true", help="Publica el APK ya compilado sin recompilar")
    args = parser.parse_args()

    root_dir = os.path.dirname(os.path.abspath(__file__))
    if args.skip_build:
        apk_path = find_and_normalize_apk(root_dir)
    else:
        apk_path = build_signed_apk(root_dir, args.version, args.build_number)

    verify_apk_integrity(apk_path)

    parts = args.version.split(".")
    major_minor = ".".join(parts[:2]) if len(parts) >= 2 else args.version
    tag_name = f"v{major_minor}.{args.build_number}"
    release_name = f"App Preventa v{args.version} (Build #{args.build_number})"
    token = get_github_token()
    publish_release(apk_path, tag_name, release_name, token)


if __name__ == "__main__":
    main()
