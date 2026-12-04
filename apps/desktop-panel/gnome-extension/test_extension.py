import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path


ROOT = Path(__file__).parent


class MonitorProbeApplication:
    def system_status(self):
        return {"schema_version": 1, "supported": True}


class GnomeExtensionFilesTest(unittest.TestCase):
    def test_metadata_is_valid(self):
        metadata = json.loads((ROOT / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["uuid"], "ai-native-linux@melonqww")
        self.assertIs(type(metadata["version"]), int)
        self.assertGreater(metadata["version"], 0)
        self.assertIn("46", metadata["shell-version"])

    def test_runtime_files_exist(self):
        for filename in (
            "extension.js",
            "runtime-client.js",
            "panel-presenter.js",
            "stylesheet.css",
            "install.sh",
            "smoke-test.sh",
            "README.md",
            "TROUBLESHOOTING.md",
        ):
            self.assertTrue((ROOT / filename).is_file(), filename)

    def test_install_reloads_live_extension_before_copy(self):
        script = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertIn('python3 "${SCRIPT_DIR}/validate_extension.py"', script)
        self.assertLess(script.index('validate_extension.py'), script.index('gnome-extensions disable'))
        self.assertIn('gnome-extensions disable "${EXTENSION_UUID}"', script)
        self.assertIn('gnome-extensions enable "${EXTENSION_UUID}"', script)
        self.assertNotIn('gnome-extensions enable "${EXTENSION_UUID}" || true', script)
        self.assertIn('gnome-extensions list --enabled', script)
        self.assertIn('AI-native Linux: panel construction failed', script)
        self.assertIn("panel_files=(metadata.json extension.js runtime-client.js", script)
        self.assertIn("panel-presenter.js web-settings.js ocr-settings.js api-settings.js i18n.js language-catalogs.js source-evidence.js chat-attachments.js active-document.js context-settings.js stylesheet.css)", script)
        self.assertIn('glib-compile-schemas "${TARGET_DIR}/schemas"', script)
        self.assertIn("install-user-service.sh", script)

    def test_native_panel_contract_is_present(self):
        source = (ROOT / "extension.js").read_text(encoding="utf-8")
        # Literal translation wrappers preserve the existing view structure.
        source = re.sub(r"\bt\(('(?:\\.|[^'\\])*')\)", r"\1", source)
        source = re.sub(r"\bt(?=`)", "", source)
        for marker in (
            "Main.layoutManager.addChrome",
            "monitors-changed",
            "this._scroll.set_child(this._messages)",
            "monitor.height * 0.52",
            "this._toggleLabel.set_text(this._collapsed ? '‹' : '›')",
            "this._collapsedTranslation = PANEL_WIDTH + PANEL_HORIZONTAL_MARGIN",
            "const toggleTarget = this._collapsed ? -4 : 0",
            "preferences-system-symbolic",
            "folder-symbolic",
            "const resizeEntry = () =>",
            "entry.clutter_text.editable = true",
            "entry.clutter_text.single_line_mode = false",
            "message.clutter_text.ellipsize = Pango.EllipsizeMode.NONE",
            "_animateHighlight",
            "Рабочая область",
            "Сообщение для вашего ИИ",
            "import {RuntimeClient, RuntimeRequestError} from './runtime-client.js'",
            "this._stylesheet = this.dir.get_child('stylesheet.css')",
            "this._theme.load_stylesheet(this._stylesheet)",
            "this._theme.unload_stylesheet(this._stylesheet)",
            "stylesheet load failed",
            "this._workspace = new ChatView(",
            "taskId => this._openTaskLedger(taskId)",
            "_openModelSelector()",
            "styleClass: 'ai-model-dialog'",
            "const SidebarView = GObject.registerClass",
            "class SidebarView extends St.Widget",
            "const SettingsView = GObject.registerClass",
            "class SettingsView extends St.Widget",
            "ai-settings-content",
            "notifications-enabled",
            "accent-color",
            "const ACCENT_COLORS = Object.freeze([",
            "this._settings.set_string('accent-color', colorId)",
            "this._preferences.connect('changed::accent-color'",
            "label: 'По умолчанию'",
            "toggle_mode: true",
            "checked: this._settings.get_boolean(key)",
            "this._settings.set_boolean(key, toggle.checked)",
            "Открыть каталог приложений",
            "_workspaceErrorNotice",
            "ai-workspace-error-note",
            "ai-workspace-error-action",
            "this._sidebar = new SidebarView(this._runtime)",
            "Состояние системы",
            "metricBlock('Загрузка ЦП', null",
            "metricBlock('Оперативная память', null",
            "Мини-диспетчер задач",
            "Быстрые системные действия",
            "Последние действия",
            "entry.grab_key_focus()",
            "entry.connect('button-press-event'",
            "const entryScroll = new St.ScrollView",
            "const entryScrollContent = new St.BoxLayout",
            "entryScrollContent.add_child(entry)",
            "entryScroll.set_height(Math.min(78, desiredHeight))",
            "const entryAdjustment = entryScroll.get_vadjustment()",
            "entryAdjustment.value = bottom",
            "ai-composer-spacer",
            "metricBlock('Батарея', null",
            "ai-process-header",
            "ai-process-heading-cpu",
            "ai-process-column-memory",
            "style_class: 'ai-sidebar-scroll'",
            "this._historyButton = this._buildHistoryButton()",
            "this._workspace = new ChatView(",
            "taskId => this._openTaskLedger(taskId)",
            "this._selectTab(0)",
            "this._sidebar.openTaskLedger(taskId)",
            "_attachFallback(error)",
            "panel construction failed",
            "this._runtime.workspaceSubmit(text, attachments)",
            "this._runtime.workspaceRun(this._workspaceRunId)",
            "this._runtime.workspaceMessages()",
            "target.clutter_text.editable = enabled",
            "this._setBusy(this._entry, Boolean(active))",
            "this._runtime.workspaceApproval(approvalRequestId, confirmed)",
            "_buildDependencyNotices",
            "_renderModelCatalog",
            "_renderDependencyNotices",
            "_showDependencyError",
            "_revealBaseModelPrompt",
            "_isBaseModelNotice",
            "_scheduleModelCatalogPoll",
            "modelCatalog",
            "respondToModel",
            "respondToOllamaProvider",
            "inferenceStatus",
            "softwareSnapshot",
            "this._runtime.softwareSnapshot()",
            "this._runtime.softwarePrepare({",
            "this._runtime.softwareRespond(",
            "this._runtime.softwareControl(",
            "this._runtime.softwareRestore(",
            "this._runtime.securitySnapshot()",
            "this._runtime.securityJobStart(payload)",
            "this._runtime.securityJobStatus(jobId)",
            "this._runtime.securityJobStatus()",
            "this._runtime.securityJobCancel(this._securityJobId)",
            "this._runtime.securityJobSettings(enabled)",
            "this._runtime.securityQuarantinePrepare(item.findingId)",
            "this._runtime.securityQuarantineCommit(",
            "this._runtime.securityQuarantineRestore(",
            "this._runtime.securityQuarantineCancel(receipt.quarantine_id)",
            "securityJobPresentation(job)",
            "securityPresentation(snapshot)",
            "Security Center",
            "_buildSectionSwitcher",
            "Система и задачи",
            "_selectSection('security')",
            "Проверки Ubuntu",
            "Активные находки",
            "Поместить в карантин",
            "Восстановить файл из карантина?",
            "Быстрая",
            "Полная",
            "Выбрать файл",
            "Выбрать папку",
            "org.freedesktop.portal.FileChooser",
            "homeRelativePathFromUri(uri)",
            "SECURITY_SCAN_TITLES[payload.target]",
            "Проверка файла",
            "Проверка папки",
            "Отменить проверку",
            "Автоматические проверки: выкл",
            "_discoverSecurityJob()",
            "notifyUser(`${scanTitle} завершена`",
            "Вы точно хотите удалить",
            "Сохранить бэкап данных приложения",
            "Язык: системный",
            "Расположение: стандартное для Snap",
            "download_speed_bps",
            "eta_seconds",
            "task.eta_seconds > 0",
            "Сохранённых бэкапов пока нет.",
            "Официальный сайт ↗",
            "SOFTWARE_ICON_ASSETS",
            "this._scroll.set_overlay_scrollbars(false)",
            "this._queueViewportRedraw();",
            "ai-software-library-sections",
            "this._settingsShortcut.ease({",
            "Shell.AppSystem.get_default().lookup_app",
            "app.request_quit()",
            "AppFavorites.getAppFavorites().addFavorite",
            "Установлено из бэкапа",
            "SOFTWARE_LAUNCH_TIMEOUT_SECONDS = 60",
            "if (section === 'catalog')",
            "shellApp.create_icon_texture(32)",
            "_loadInferenceLifecycle",
            "_requestInferenceStatus",
            "this._runtime.request('POST', '/v1/inference/status')",
            "Ошибка проверки локального ИИ",
            "Ошибка интерфейса локального ИИ",
            "inference notice rendering failed",
            "toggle_mode: true",
            "Не удалось загрузить",
            "Ошибка установки Ollama",
            "Хорошо",
            "Не показывать",
            "Открыть каталог приложений",
            "Открыть Task Ledger",
            "_renderWorkspaceMessages",
            "this._runtime.respondToApproval",
            "this._runtime.indexStatus()",
            "this._runtime.tasks()",
            "this._runtime.taskDetail(taskId)",
            "this._runtime.systemStatus()",
            "this._runtime.systemStatus({",
            "this._runtime.checkSystemUpdates()",
            "launchSystemApp(['gnome-control-center'])",
            "launchUpdateManager()",
            "_openProcessesOverlay",
            "_openHistoryOverlay",
            "ai-sidebar-overlay",
            "executionPresentation(result)",
            "monitorPresentation(snapshot)",
            "systemPresentation(health, capabilities, index)",
            "taskDetailPresentation(task)",
        ):
            self.assertIn(marker, source)
        self.assertNotIn("new St.Switch", source)
        self.assertNotIn("St.CheckButton", source)
        self.assertNotIn("_openSecurity()", source)
        self.assertNotIn("Gemma 2 2B", source)
        self.assertNotIn("Qwen 3 1.7B", source)
        self.assertNotIn("Qwen 3.5 4B", source)
        self.assertNotIn("clip_to_allocation: true", source)
        self.assertIn(
            "'Открыть ›',\n            () => this._openSoftware('catalog')",
            source,
        )

    def test_software_catalog_icons_are_bundled(self):
        assets = ROOT / "assets" / "software-icons"
        expected = {
            "steam.png",
            "discord.png",
            "spotify.png",
            "telegram.png",
            "vlc.png",
            "code.png",
            "chromium.png",
            "firefox.png",
            "obsstudio.png",
            "blender.png",
            "inkscape.png",
            "gimp.png",
            "slack.png",
            "zoom.png",
            "postman.png",
            "pycharm.png",
            "intellijidea.png",
            "libreoffice.png",
            "thunderbird.png",
            "bitwarden.png",
        }
        self.assertEqual(expected, {path.name for path in assets.iterdir() if path.suffix in {".svg", ".png"}})
        for filename in expected:
            self.assertTrue((assets / filename).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
        install = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertIn('cp -R "${SCRIPT_DIR}/assets" "${TARGET_DIR}/assets"', install)

    def test_runtime_client_uses_closed_authenticated_ipc_contract(self):
        source = (ROOT / "runtime-client.js").read_text(encoding="utf-8")
        for marker in (
            "GLib.get_user_runtime_dir()",
            "new Gio.UnixSocketAddress",
            "GLib.uuid_string_random()",
            "version: IPC_VERSION",
            "request_id: requestId",
            "MAX_MESSAGE_BYTES = 64 * 1024",
            "envelope.request_id !== requestId",
            "'/v1/intent/compile'",
            "'/v1/plan/execute'",
            "'/v1/approval/respond'",
            "'/v1/index-status'",
            "'/v1/system-status'",
            "'/v1/system-updates/check'",
            "'/v1/tasks'",
            "'/v1/tasks/detail'",
            "'/v1/workspace/submit'",
            "'/v1/workspace/run'",
            "'/v1/workspace/runs'",
            "'/v1/workspace/messages'",
            "'/v1/workspace/approval/respond'",
            "'/v1/models/catalog'",
            "'/v1/models/respond'",
            "'/v1/providers/ollama/status'",
            "'/v1/providers/ollama/respond'",
            "'/v1/inference/status'",
            "'/v1/software/snapshot'",
            "'/v1/software/prepare'",
            "'/v1/software/respond'",
            "'/v1/software/control'",
            "'/v1/software/restore'",
            "'/v1/security/snapshot'",
            "'/v1/security/scan'",
            "'/v1/security/jobs/start'",
            "'/v1/security/jobs/status'",
            "'/v1/security/jobs/cancel'",
            "'/v1/security/jobs/history'",
            "'/v1/security/jobs/settings'",
        ):
            self.assertIn(marker, source)
        self.assertNotIn("http://", source)
        extension = (ROOT / "extension.js").read_text(encoding="utf-8")
        self.assertNotIn("Подтверждать за меня", extension)
        self.assertNotIn("Подтверждать за меня", source)
        self.assertNotIn("security-high-symbolic", source)
        self.assertNotIn("['apt-get'", extension)

    def test_installer_refreshes_runtime_before_enabling_panel(self):
        source = (ROOT / "install.sh").read_text(encoding="utf-8")
        runtime = 'bash "${REPOSITORY_ROOT}/deployments/systemd/install-user-service.sh"'
        self.assertIn(runtime, source)
        self.assertLess(source.index(runtime), source.index("panel_files=("))
        self.assertIn('cmp -s "${SCRIPT_DIR}/${panel_file}"', source)
        self.assertIn("Connecting the core runtime...", source)
        self.assertNotIn("файлы панели побайтно совпадают", source)

    def test_panel_presenter_scenarios(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        result = subprocess.run(
            [node, str(ROOT / "tests" / "panel_presenter.test.js")],
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_web_settings_and_security_recovery_behaviour(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        for script in ("web_settings_test.cjs", "security_recovery.test.js", "ocr_settings_test.cjs", "api_settings_test.cjs", "i18n.test.js", "chat_attachments.test.cjs", "chat_attachment_submit.test.cjs", "context_active.test.cjs"):
            with self.subTest(script=script):
                result = subprocess.run(
                    [node, str(ROOT / "tests" / script)],
                    cwd=ROOT.parents[2], capture_output=True, text=True, timeout=20,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_workspace_polling_recovers_after_connection_errors(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        result = subprocess.run(
            [node, str(ROOT / "tests" / "workspace_polling.test.js")],
            capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_model_selection_dialog_behaviour(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        result = subprocess.run(
            [node, str(ROOT / "tests" / "model_selection.test.js")],
            capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_software_snapshot_recovers_after_connection_error(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        result = subprocess.run(
            [node, str(ROOT / "tests" / "software_snapshot.test.js")],
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_linux_smoke_script_checks_real_shell_state(self):
        script = ROOT / "smoke-test.sh"
        source = script.read_text(encoding="utf-8")
        for marker in (
            "gnome-shell --version",
            'gnome-extensions enable "${EXTENSION_UUID}"',
            "gnome-extensions list --enabled",
            "journalctl --user",
            "panel construction failed",
            "runtime Unix socket доступен",
            "RESULT: READY FOR VISUAL CHECK",
        ):
            self.assertIn(marker, source)
        bash = shutil.which("bash") if sys.platform.startswith("linux") else None
        if bash is not None:
            result = subprocess.run(
                [bash, "-n", str(script)], capture_output=True, text=True, timeout=10
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_panel_surface_does_not_paint_behind_toggle(self):
        stylesheet = (ROOT / "stylesheet.css").read_text(encoding="utf-8")
        self.assertIn(".ai-native-shell", stylesheet)
        self.assertIn("background-color: transparent;", stylesheet)
        self.assertIn(".ai-panel-content", stylesheet)
        self.assertIn("box-shadow: 0 18px 52px", stylesheet)
        self.assertIn("margin-top: 5px", stylesheet)
        self.assertIn("border-radius: 22px;", stylesheet)
        self.assertIn("font-weight: 700;", stylesheet)
        self.assertIn("border-radius: 21px 21px 0 0;", stylesheet)
        self.assertIn("margin: 0 7px 6px 4px;", stylesheet)
        self.assertIn("max-height: 78px;", stylesheet)
        self.assertIn("margin-top: 2px;", stylesheet)
        self.assertIn(".ai-dependency-error", stylesheet)
        self.assertIn(".ai-dependency-ok", stylesheet)
        self.assertIn(".ai-dependency-check:checked", stylesheet)

    @unittest.skipUnless(sys.platform.startswith("linux"), "requires Linux Unix IPC")
    def test_gjs_runtime_client_reaches_authenticated_unix_server(self):
        gjs = shutil.which("gjs")
        if gjs is None:
            self.skipTest("gjs is not installed")
        from ai_native_linux.unix_socket import create_unix_server

        root = Path(tempfile.mkdtemp(prefix="ai-native-gjs-"))
        os.chmod(root, 0o700)
        server = create_unix_server(MonitorProbeApplication(), root / "runtime.sock")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            probe = ROOT / "tests" / "runtime_client_probe.js"
            result = subprocess.run(
                [gjs, "-m", str(probe), str(server.socket_path)],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                json.loads(result.stdout.strip()),
                {"status": "ok", "system": {"schema_version": 1, "supported": True}},
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
            shutil.rmtree(root, ignore_errors=True)

    @unittest.skipUnless(sys.platform.startswith("linux"), "requires Linux GJS")
    def test_panel_presenter_loads_in_gjs(self):
        gjs = shutil.which("gjs")
        if gjs is None:
            self.skipTest("gjs is not installed")
        probe = ROOT / "tests" / "presenter_probe.js"
        result = subprocess.run(
            [gjs, "-m", str(probe)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout.strip()), {"status": "ok"})


if __name__ == "__main__":
    unittest.main()
