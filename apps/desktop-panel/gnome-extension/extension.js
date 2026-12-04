import {t, availableLanguages, currentLanguage, setLanguage} from './i18n.js';
import {loadLanguageCatalogs} from './language-catalogs.js';
import St from 'gi://St';
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GObject from 'gi://GObject';
import GLib from 'gi://GLib';
import Pango from 'gi://Pango';
import Shell from 'gi://Shell';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as AppFavorites from 'resource:///org/gnome/shell/ui/appFavorites.js';
import * as ModalDialog from 'resource:///org/gnome/shell/ui/modalDialog.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import {RuntimeClient, RuntimeRequestError} from './runtime-client.js';
import {createWebSettings} from './web-settings.js';
import {createOcrSettings} from './ocr-settings.js';
import {createChatAttachments} from './chat-attachments.js';
import {createActiveDocument} from './active-document.js';
import {createContextSettings} from './context-settings.js';
import {createApiSettings} from './api-settings.js';
import {
    approvalPresentation,
    compilationMessage,
    executionPresentation,
    formatBytes,
    monitorPresentation,
    runtimeErrorMessage,
    securityPresentation,
    securityJobPresentation,
    systemPresentation,
    systemUpdatePresentation,
    taskDetailPresentation,
    taskRowLabel,
} from './panel-presenter.js';

const PANEL_WIDTH = 468;
const DEFAULT_PANEL_HEIGHT = 420;
const MAX_PANEL_HEIGHT = 560;
const MIN_PANEL_HEIGHT = 360;
const TOGGLE_WIDTH = 26;
const SHELL_WIDTH = PANEL_WIDTH + TOGGLE_WIDTH;
const PANEL_HORIZONTAL_MARGIN = 20;
const PANEL_BOTTOM_MARGIN = 18;
const TOGGLE_DURATION = 260;
const TAB_HEIGHT = 43;
const SOFTWARE_LAUNCH_TIMEOUT_SECONDS = 60;
let notificationSettings = null;
const PORTAL_BUS_NAME = 'org.freedesktop.portal.Desktop';
const PORTAL_OBJECT_PATH = '/org/freedesktop/portal/desktop';
const PORTAL_FILE_CHOOSER = 'org.freedesktop.portal.FileChooser';
const PORTAL_REQUEST = 'org.freedesktop.portal.Request';
const SECURITY_SCAN_TITLES = Object.freeze({
    get quick() { return t('Быстрая проверка'); },
    get full() { return t('Полная проверка'); },
    get file() { return t('Проверка файла'); },
    get folder() { return t('Проверка папки'); },
});
const SOFTWARE_ICON_ASSETS = Object.freeze({
    steam: 'steam.png',
    discord: 'discord.png',
    spotify: 'spotify.png',
    'telegram-desktop': 'telegram.png',
    vlc: 'vlc.png',
    code: 'code.png',
    chromium: 'chromium.png',
    firefox: 'firefox.png',
    'obs-studio': 'obsstudio.png',
    blender: 'blender.png',
    inkscape: 'inkscape.png',
    gimp: 'gimp.png',
    slack: 'slack.png',
    'zoom-client': 'zoom.png',
    postman: 'postman.png',
    'pycharm-community': 'pycharm.png',
    'intellij-idea-community': 'intellijidea.png',
    libreoffice: 'libreoffice.png',
    thunderbird: 'thunderbird.png',
    bitwarden: 'bitwarden.png',
});
const ACCENT_COLORS = Object.freeze([
    {id: 'blue', color: '#3584e4', get label() { return t('Синий'); }},
    {id: 'purple', color: '#9141ac', get label() { return t('Фиолетовый'); }},
    {id: 'teal', color: '#2190a4', get label() { return t('Бирюзовый'); }},
    {id: 'green', color: '#3a944a', get label() { return t('Зелёный'); }},
    {id: 'yellow', color: '#c88800', get label() { return t('Жёлтый'); }},
    {id: 'orange', color: '#e66100', get label() { return t('Оранжевый'); }},
    {id: 'red', color: '#e01b24', get label() { return t('Красный'); }},
    {id: 'pink', color: '#d56199', get label() { return t('Розовый'); }},
]);
const TabButton = GObject.registerClass(
class TabButton extends St.Button {
    _init(label, icon) {
        super._init({style_class: 'ai-tab', can_focus: true, x_expand: true});
        this._active = false;
        this._hovered = false;

        const content = new St.BoxLayout({
            style_class: 'ai-tab-content',
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._highlight = new St.Widget({
            style_class: 'ai-tab-highlight',
            x_expand: true,
            y_expand: true,
        });
        this._icon = new St.Icon({
            icon_name: icon,
            style_class: icon === 'preferences-system-symbolic'
                ? 'ai-tab-icon ai-tab-icon-settings'
                : 'ai-tab-icon',
        });
        this._label = new St.Label({
            text: label,
            style_class: 'ai-tab-label',
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER,
        });
        content.add_child(this._icon);
        content.add_child(this._label);
        const layeredContent = new St.Widget({layout_manager: new Clutter.BinLayout(), x_expand: true, y_expand: true});
        layeredContent.add_child(this._highlight);
        layeredContent.add_child(content);
        this.set_child(layeredContent);
        this._highlight.set_opacity(0);
        this._highlight.set_scale(0.72, 0.72);

        this.connect('enter-event', () => {
            this._hovered = true;
            this._animateHighlight(true);
        });
        this.connect('leave-event', () => {
            this._hovered = false;
            this._animateHighlight(this._active);
        });
    }

    setActive(active) {
        this._active = active;
        this._animateHighlight(active || this._hovered);
    }

    setAccentColor(color) {
        this._highlight.set_style(color ? `background-color: ${color};` : '');
    }

    _animateHighlight(visible) {
        this._highlight.ease({
            opacity: visible ? 255 : 0,
            scale_x: visible ? 1 : 0.72,
            scale_y: visible ? 1 : 0.72,
            duration: 320,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
        });
    }
});

const ChatView = GObject.registerClass(
class ChatView extends St.BoxLayout {
    _init(runtime, onTaskLedger = null, onOpenSettings = null) {
        super._init({
            vertical: true,
            style_class: 'ai-chat-view',
            x_expand: true,
            y_expand: true,
        });

        this._runtime = runtime;
        this._onTaskLedger = onTaskLedger;
        this._onOpenSettings = onOpenSettings;
        this._busy = false;
        this._compressionBusy = false;
        this._contextPollSourceId = 0;
        this._contextPollInFlight = false;
        this._modelSelectionInFlight = false;
        this._modelSelectionGeneration = 0;
        this._modelDialog = null;
        this._disposed = false;
        this._workspaceRunId = null;
        this._workspacePollSourceId = 0;
        this._workspacePollInFlight = false;
        this._workspaceRunStages = new Map();
        this._workspacePollErrorShown = false;
        this._modelCatalogPollSourceId = 0;
        this._inferenceLifecycleInFlight = false;
        this._inferencePollDelayMs = 15_000;
        this._modelCatalog = null;
        this._providerStatus = null;
        this._baseModelPromptInFlight = false;
        this._baseModelPromptShown = false;
        this.connect('destroy', () => {
            this._disposed = true;
            if (this._contextPollSourceId) GLib.Source.remove(this._contextPollSourceId);
            this._attachments?.destroy();
            this._activeDocument?.destroy();
            this._modelDialog?.close();
            this._modelDialog = null;
            if (this._workspacePollSourceId) {
                GLib.Source.remove(this._workspacePollSourceId);
                this._workspacePollSourceId = 0;
            }
            if (this._modelCatalogPollSourceId) {
                GLib.Source.remove(this._modelCatalogPollSourceId);
                this._modelCatalogPollSourceId = 0;
            }
        });
        this._messages = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-messages',
            x_expand: true,
        });

        this._scroll = new St.ScrollView({
            style_class: 'ai-scroll',
            x_expand: true,
            y_expand: true,
        });
        this._scroll.set_policy(St.PolicyType.NEVER, St.PolicyType.AUTOMATIC);
        this._scroll.set_child(this._messages);
        this.add_child(this._scroll);

        this._dependencyNotices = this._buildDependencyNotices();
        // Model/provider controls live in Settings. Workspace only exposes a
        // compact link when the runtime says that a dependency is missing.

        this._composer = this._buildComposer();
        this._contextNotice = new St.Label({text: '', style_class: 'ai-context-progress', x_expand: true});
        this._contextNotice.clutter_text.line_wrap = true;
        this._contextNotice.hide();
        this.add_child(this._contextNotice);
        this.add_child(this._composer);
        this._contextPollSourceId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1000, () => {
            if (this._disposed) return GLib.SOURCE_REMOVE;
            this._pollContextState();
            return GLib.SOURCE_CONTINUE;
        });
        this._pollContextState();
        this._activeDocument.load();
        GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._loadWorkspace();
            this._loadInferenceLifecycle();
            return GLib.SOURCE_REMOVE;
        });
    }

    _buildDependencyNotices() {
        const stack = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-dependency-stack',
            x_expand: true,
        });
        stack.hide();
        return stack;
    }

    _dependencyReason(reason) {
        const labels = {
            archive_digest_mismatch: t('не совпала контрольная сумма архива'),
            archive_missing_executable: t('в архиве отсутствует исполняемый файл'),
            download_incomplete: t('загрузка была прервана'),
            insufficient_disk_space: t('недостаточно места на диске'),
            install_failed: t('установщик завершился с ошибкой'),
            install_interrupted: t('установка была прервана'),
            platform_unsupported: t('эта платформа не поддерживается'),
            provider_status_unavailable: t('модуль Ollama не ответил'),
            external_server_unavailable: t('системная служба Ollama не запущена'),
            provider_server_start_failed: t('не удалось запустить локальную Ollama'),
            model_catalog_unavailable: t('каталог Qwen и LLaMA не ответил'),
            model_status_missing: t('модель отсутствует в ответе каталога'),
            model_status_unavailable: t('не удалось получить состояние выбранной модели'),
            release_asset_missing: t('файл релиза не найден'),
            release_digest_missing: t('у релиза отсутствует контрольная сумма'),
            unsafe_download_redirect: t('получен небезопасный адрес загрузки'),
            user_decision_required: t('требуется решение пользователя'),
        };
        if (typeof reason !== 'string' || !reason)
            return t('неизвестная ошибка');
        return labels[reason] ?? reason.split('_').join(' ');
    }

    _errorNotice(title, body) {
        const card = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-dependency-notice ai-dependency-error',
            x_expand: true,
        });
        card.add_child(new St.Label({
            text: title,
            style_class: 'ai-dependency-title ai-dependency-error-title',
            x_expand: true,
        }));
        const description = new St.Label({
            text: body,
            style_class: 'ai-dependency-body',
            x_expand: true,
        });
        description.clutter_text.line_wrap = true;
        description.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        card.add_child(description);
        const actions = new St.BoxLayout({
            style_class: 'ai-dependency-actions',
            x_expand: true,
        });
        const okay = new St.Button({
            label: t('Хорошо'),
            style_class: 'ai-dependency-ok',
            x_expand: false,
        });
        okay.connect('clicked', () => card.hide());
        actions.add_child(new St.Widget({style_class: 'ai-dependency-spacer', x_expand: true}));
        actions.add_child(okay);
        card.add_child(actions);
        return card;
    }

    _showDependencyError(card, title, body) {
        card.hide();
        this._dependencyNotices.add_child(this._errorNotice(title, body));
        this._dependencyNotices.show();
    }

    _dependencyNotice(model) {
        const displayName = typeof model.display_name === 'string'
            ? model.display_name
            : model.provider_model;
        const providerModel = typeof model.provider_model === 'string'
            ? model.provider_model
            : '';
        const state = typeof model.state === 'string' ? model.state : 'consent_required';
        const reason = typeof model.reason === 'string' ? model.reason : '';
        const isDownloading = state === 'starting' || state === 'downloading';
        const isOllamaMissing = reason === 'ollama_not_installed';
        let body;
        if (isOllamaMissing) {
            body = t`Для ${displayName} нужна Ollama. Откройте каталог приложений, чтобы установить её.`;
        } else if (isDownloading) {
            const progress = Number.isInteger(model.progress_percent)
                ? ` ${model.progress_percent}%`
                : '';
            body = t`Загрузка модели ${displayName} выполняется в фоне.${progress}`;
        } else if (state === 'error') {
            body = t`Не удалось загрузить ${displayName}: ${this._dependencyReason(reason)}. Откройте каталог для повтора.`;
        } else {
            body = t`Модель ${displayName}${providerModel ? ` (${providerModel})` : ''} не установлена. Откройте каталог приложений для загрузки.`;
        }
        const card = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-dependency-notice',
            x_expand: true,
        });
        card.add_child(new St.Label({
            text: t('Внимание'),
            style_class: 'ai-dependency-title',
            x_expand: true,
        }));
        const description = new St.Label({
            text: body,
            style_class: 'ai-dependency-body',
            x_expand: true,
        });
        description.clutter_text.line_wrap = true;
        description.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        card.add_child(description);

        const actions = new St.BoxLayout({
            style_class: 'ai-dependency-actions',
            x_expand: true,
        });
        const hide = new St.Button({
            label: t('Скрыть'),
            style_class: 'ai-dependency-hide',
        });
        const neverShow = new St.Button({
            label: t('Не показывать'),
            style_class: 'ai-dependency-check',
            can_focus: true,
            toggle_mode: true,
        });
        const install = new St.Button({
            label: t('Открыть каталог приложений'),
            style_class: 'ai-dependency-install',
        });
        const setBusy = busy => {
            hide.reactive = !busy;
            neverShow.reactive = !busy;
            install.reactive = Boolean(this._onOpenSettings);
        };
        const respond = async decision => {
            setBusy(true);
            try {
                await this._runtime.respondToModel(model.model_id, decision);
                if (model.model_id === 'workspace.qwen')
                    this._baseModelPromptShown = false;
                card.hide();
                this._loadInferenceLifecycle();
            } catch (error) {
                this._showDependencyError(
                    card,
                    t('Ошибка загрузки модели'),
                    t`Не удалось сохранить решение для ${displayName}.\nПричина: ${this._friendlyError(error)}.`,
                );
            }
        };
        hide.connect('clicked', () => respond('later'));
        neverShow.connect('clicked', () => {
            if (neverShow.checked)
                respond('never');
        });
        install.connect('clicked', () => this._onOpenSettings?.());
        if (isDownloading)
            setBusy(true);
        actions.add_child(hide);
        actions.add_child(neverShow);
        actions.add_child(new St.Widget({style_class: 'ai-dependency-spacer', x_expand: true}));
        actions.add_child(install);
        card.add_child(actions);
        return card;
    }

    _providerNotice(status) {
        const state = typeof status.state === 'string' ? status.state : 'consent_required';
        const reason = typeof status.reason === 'string' ? status.reason : '';
        const isInstalling = ['starting', 'downloading', 'installing'].includes(state);
        if (state === 'unsupported') {
            return this._errorNotice(
                t('Ошибка установки Ollama'),
                t`Не удалось подготовить Ollama.\nПричина: ${this._dependencyReason(reason)}.`,
            );
        }
        let body;
        if (isInstalling) {
            const progress = Number.isInteger(status.progress_percent)
                ? ` ${status.progress_percent}%`
                : '';
            body = t`Установка Ollama выполняется в фоне.${progress}`;
        } else if (state === 'error') {
            body = t`Не удалось подготовить Ollama: ${this._dependencyReason(reason)}. Откройте каталог для повтора.`;
        } else {
            body = t('Ollama не установлена. Откройте каталог приложений, чтобы начать установку.');
        }
        const card = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-dependency-notice',
            x_expand: true,
        });
        card.add_child(new St.Label({
            text: t('Внимание'),
            style_class: 'ai-dependency-title',
            x_expand: true,
        }));
        const description = new St.Label({
            text: body,
            style_class: 'ai-dependency-body',
            x_expand: true,
        });
        description.clutter_text.line_wrap = true;
        description.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        card.add_child(description);
        const actions = new St.BoxLayout({
            style_class: 'ai-dependency-actions',
            x_expand: true,
        });
        const hide = new St.Button({label: t('Скрыть'), style_class: 'ai-dependency-hide'});
        const neverShow = new St.Button({
            label: t('Не показывать'),
            style_class: 'ai-dependency-check',
            can_focus: true,
            toggle_mode: true,
        });
        const install = new St.Button({
            label: isInstalling ? t('Показать установку') : t('Открыть каталог приложений'),
            style_class: 'ai-dependency-install',
        });
        const setBusy = busy => {
            hide.reactive = !busy;
            neverShow.reactive = !busy;
            install.reactive = Boolean(this._onOpenSettings);
        };
        const respond = async decision => {
            setBusy(true);
            try {
                await this._runtime.respondToOllamaProvider(decision);
                card.hide();
                this._loadInferenceLifecycle();
            } catch (error) {
                this._showDependencyError(
                    card,
                    t('Ошибка установки Ollama'),
                    t`Не удалось сохранить решение для Ollama.\nПричина: ${this._friendlyError(error)}.`,
                );
            }
        };
        hide.connect('clicked', () => respond('later'));
        neverShow.connect('clicked', () => {
            if (neverShow.checked)
                respond('never');
        });
        install.connect('clicked', () => this._onOpenSettings?.());
        if (isInstalling)
            setBusy(true);
        actions.add_child(hide);
        actions.add_child(neverShow);
        actions.add_child(new St.Widget({style_class: 'ai-dependency-spacer', x_expand: true}));
        actions.add_child(install);
        card.add_child(actions);
        return card;
    }

    _renderDependencyNotices() {
        const models = Array.isArray(this._modelCatalog?.models) ? this._modelCatalog.models : [];
        const visibleCards = [];
        const provider = this._providerStatus;
        const providerReady = !provider || provider.state === 'ready';
        if (provider && (provider.prompt_required === true ||
            ['starting', 'downloading', 'installing', 'error', 'unsupported'].includes(provider.state))) {
            visibleCards.push(this._providerNotice(provider));
        }
        const visibleModels = providerReady ? models.filter(model => {
            if (!model || typeof model !== 'object' || typeof model.model_id !== 'string')
                return false;
            if (model.reason === 'ollama_not_installed')
                return false;
            if (model.effective_state === 'blocked')
                return false;
            const promptRequired = typeof model.effective_prompt_required === 'boolean'
                ? model.effective_prompt_required
                : model.prompt_required === true;
            if (promptRequired)
                return true;
            const state = typeof model.effective_state === 'string'
                ? model.effective_state
                : model.state;
            return ['starting', 'downloading', 'error', 'unavailable'].includes(state);
        }) : [];
        for (const model of visibleModels)
            visibleCards.push(this._dependencyNotice(model));
        this._dependencyNotices.destroy_all_children();
        for (const card of visibleCards)
            this._dependencyNotices.add_child(card);
        if (visibleCards.length > 0)
            this._dependencyNotices.show();
        else
            this._dependencyNotices.hide();

        this._scheduleModelCatalogPoll();
    }

    _renderModelCatalog(catalog) {
        this._modelCatalog = this._baseModelPromptShown
            ? this._withBaseModelPrompt(catalog)
            : catalog;
        this._renderDependencyNotices();
    }

    _scheduleModelCatalogPoll() {
        if (this._disposed || this._modelCatalogPollSourceId)
            return;
        this._modelCatalogPollSourceId = GLib.timeout_add(
            GLib.PRIORITY_DEFAULT,
            this._inferencePollDelayMs,
            () => {
                this._modelCatalogPollSourceId = 0;
                if (this._disposed)
                    return GLib.SOURCE_REMOVE;
                this._loadInferenceLifecycle();
                return GLib.SOURCE_REMOVE;
            },
        );
    }

    async _loadInferenceLifecycle() {
        if (this._modelCatalogPollSourceId) {
            GLib.Source.remove(this._modelCatalogPollSourceId);
            this._modelCatalogPollSourceId = 0;
        }
        if (this._inferenceLifecycleInFlight || this._disposed)
            return;
        this._inferenceLifecycleInFlight = true;
        const modelGeneration = this._modelSelectionGeneration;
        let snapshot;
        try {
            try {
                snapshot = await this._requestInferenceStatus();
            } catch (error) {
                if (!this._disposed)
                    this._showInferenceTransportError(error);
                return;
            }
            if (this._disposed)
                return;
            if (modelGeneration !== this._modelSelectionGeneration) {
                this._scheduleModelCatalogPoll();
                return;
            }
            this._providerStatus = snapshot?.provider ?? null;
            if (typeof snapshot?.active_model === 'string')
                this._modelLabel.set_text(snapshot.active_model_display_name ?? snapshot.active_model);
            this._inferencePollDelayMs = [
                'provider_preparing',
                'models_preparing',
            ].includes(snapshot?.state) ? 1_000 : 15_000;
            const catalog = {
                schema_version: snapshot?.schema_version ?? 1,
                models: Array.isArray(snapshot?.models) ? snapshot.models : [],
            };
            this._modelCatalog = this._baseModelPromptShown
                ? this._withBaseModelPrompt(catalog)
                : catalog;
            try {
                this._renderDependencyNotices();
            } catch (error) {
                logError(error, 'AI-native Linux: inference notice rendering failed');
                this._dependencyNotices.destroy_all_children();
                this._dependencyNotices.add_child(this._errorNotice(
                    t('Ошибка интерфейса локального ИИ'),
                    t('Backend ответил правильно, но панель не смогла показать окно Ollama и моделей.'),
                ));
                this._dependencyNotices.show();
                this._inferencePollDelayMs = 15_000;
                this._scheduleModelCatalogPoll();
            }
        } finally {
            this._inferenceLifecycleInFlight = false;
        }
    }

    _showInferenceTransportError(error) {
        this._dependencyNotices.destroy_all_children();
        this._dependencyNotices.add_child(this._errorNotice(
            t('Ошибка проверки локального ИИ'),
            t`Не удалось получить состояние Ollama, Qwen и LLaMA.\nПричина: ${this._friendlyError(error)}.`,
        ));
        this._dependencyNotices.show();
        this._inferencePollDelayMs = 5_000;
        this._scheduleModelCatalogPoll();
    }

    _requestInferenceStatus() {
        // GNOME Shell may retain an imported runtime-client.js module when an
        // extension is disabled, replaced and enabled in the same session.
        // The generic IPC method exists in older clients and keeps a panel
        // update compatible until the next Shell session reloads all modules.
        if (typeof this._runtime.inferenceStatus === 'function')
            return this._runtime.inferenceStatus();
        return this._runtime.request('POST', '/v1/inference/status');
    }

    _isBaseModelNotice(message) {
        if (!message || typeof message.content !== 'string')
            return false;
        return /базовая модель|base model/i.test(message.content);
    }

    _withBaseModelPrompt(catalog) {
        const models = Array.isArray(catalog?.models)
            ? catalog.models.map(model => ({...model}))
            : [];
        const qwen = models.find(model => model?.model_id === 'workspace.qwen');
        if (qwen) {
            qwen.prompt_required = true;
            qwen.state = 'consent_required';
            qwen.decision = 'unset';
            qwen.reason = 'user_decision_required';
        } else {
            models.unshift({
                model_id: 'workspace.qwen',
                provider: 'ollama',
                provider_model: 'qwen3.5:2b',
                display_name: t('Базовая модель'),
                required: true,
                prompt_required: true,
                state: 'consent_required',
                decision: 'unset',
                reason: 'user_decision_required',
            });
        }
        return {...(catalog ?? {schema_version: 1}), models};
    }

    async _revealBaseModelPrompt() {
        if (this._baseModelPromptShown || this._baseModelPromptInFlight || this._disposed)
            return;
        this._baseModelPromptShown = true;
        this._baseModelPromptInFlight = true;
        try {
            const lifecycleResult = await Promise.allSettled([
                this._requestInferenceStatus(),
            ]);
            if (this._disposed)
                return;
            if (lifecycleResult[0].status === 'fulfilled') {
                const snapshot = lifecycleResult[0].value;
                this._providerStatus = snapshot?.provider ?? null;
                this._modelCatalog = {
                    schema_version: snapshot?.schema_version ?? 1,
                    models: Array.isArray(snapshot?.models) ? snapshot.models : [],
                };
            }

            this._modelCatalog = this._withBaseModelPrompt(this._modelCatalog);
            this._renderDependencyNotices();
        } finally {
            this._baseModelPromptInFlight = false;
        }
    }

    _assistant(text, styleClass = 'ai-assistant-message') {
        const message = new St.Label({
            text,
            style_class: styleClass,
            x_expand: true,
        });
        message.clutter_text.line_wrap = true;
        message.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        message.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
        message.clutter_text.single_line_mode = false;
        return message;
    }

    _user(text) {
        const message = new St.Label({
            text,
            style_class: 'ai-user-message',
            x_align: Clutter.ActorAlign.END,
        });
        message.clutter_text.line_wrap = true;
        message.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        message.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
        message.clutter_text.single_line_mode = false;
        return message;
    }

    _buildComposer() {
        const composer = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-composer',
            x_expand: true,
        });
        this._attachments = createChatAttachments({
            runtime: this._runtime,
            chooseFile: async () => {
                const uri = await chooseLocalSecurityTarget(false, t('Выберите файл'), true);
                if (!uri || !uri.startsWith('file://')) return null;
                return Gio.File.new_for_uri(uri).get_path();
            },
            onChanged: () => { if (this._send && !this._disposed) this._setBusy(null, this._busy); },
        });
        composer.add_child(this._attachments.actor);
        this._activeDocument = createActiveDocument({runtime: this._runtime,
            onChanged: () => { if (this._send && !this._disposed) this._setBusy(null, this._busy); }});
        composer.add_child(this._activeDocument.actor);
        const entry = new St.Entry({
            style_class: 'ai-entry',
            hint_text: t('Сообщение для вашего ИИ'),
            can_focus: true,
            reactive: true,
            x_expand: true,
        });
        entry.clutter_text.line_wrap = true;
        entry.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        entry.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
        entry.clutter_text.single_line_mode = false;
        entry.clutter_text.editable = true;
        entry.clutter_text.activatable = true;
        this._entry = entry;
        // Shell chrome does not always route keyboard focus to an St.Entry
        // after a pointer click.  Explicitly grabbing focus keeps the field
        // editable even when the panel was opened over another application.
        const focusEntry = () => {
            entry.grab_key_focus();
            entry.clutter_text.set_cursor_position(-1);
        };
        entry.connect('button-press-event', () => {
            focusEntry();
            return Clutter.EVENT_PROPAGATE;
        });
        entry.connect('key-focus-in', () => entry.add_style_class_name('focused'));
        entry.connect('key-focus-out', () => entry.remove_style_class_name('focused'));
        const entryScroll = new St.ScrollView({
            style_class: 'ai-entry-scroll',
            x_expand: true,
        });
        entryScroll.set_policy(St.PolicyType.NEVER, St.PolicyType.AUTOMATIC);
        const entryScrollContent = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-entry-scroll-content',
            x_expand: true,
        });
        const resizeEntry = () => {
            const text = entry.get_text();
            const estimatedLines = text.split('\n').reduce((count, line) =>
                count + Math.max(1, Math.ceil(line.length / 54)), 0);
            const desiredHeight = Math.max(20, estimatedLines * 19 + 2);
            entry.set_height(desiredHeight);
            entryScrollContent.set_height(desiredHeight);
            entryScroll.set_height(Math.min(78, desiredHeight));
        };
        entry.clutter_text.connect('text-changed', resizeEntry);
        entryScrollContent.add_child(entry);
        entryScroll.set_child(entryScrollContent);
        const entryAdjustment = entryScroll.get_vadjustment();
        const keepEntryAtEnd = () => {
            const lower = Number(entryAdjustment.lower ?? 0);
            const upper = Number(entryAdjustment.upper ?? 0);
            const pageSize = Number(entryAdjustment.page_size ?? 0);
            const bottom = Math.max(
                lower,
                upper - pageSize,
            );
            entryAdjustment.value = bottom;
        };
        entryAdjustment.connect('notify::upper', keepEntryAtEnd);
        entryAdjustment.connect('notify::page-size', keepEntryAtEnd);
        composer.add_child(entryScroll);
        resizeEntry();
        keepEntryAtEnd();

        const actions = new St.BoxLayout({style_class: 'ai-composer-actions', x_expand: true});
        this._attach = new St.Button({label: '+', style_class: 'ai-attach', can_focus: true,
            accessible_name: t('Прикрепить файл')});
        this._attach.connect('clicked', () => this._attachments.addFromPicker());
        actions.add_child(this._attach);

        const modelControl = new St.Widget({
            style_class: 'ai-model-control',
            layout_manager: new Clutter.FixedLayout(),
        });
        modelControl.set_size(145, 34);
        const modelButton = new St.Button({
            style_class: 'ai-model',
            can_focus: true,
            accessible_name: t('Выбрать модель'),
        });
        this._modelButton = modelButton;
        modelButton.connect('clicked', () => this._openModelSelector());
        modelButton.set_size(145, 34);
        const modelContent = new St.BoxLayout({
            style_class: 'ai-model-content',
            x_expand: true,
        });
        const modelLabel = new St.Label({
            text: t('Модель…'),
            style_class: 'ai-model-label',
            x_expand: true,
            x_align: Clutter.ActorAlign.END,
        });
        modelLabel.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        this._modelLabel = modelLabel;
        modelContent.add_child(modelLabel);
        modelContent.add_child(new St.Icon({icon_name: 'pan-down-symbolic', style_class: 'ai-model-chevron'}));
        modelButton.set_child(modelContent);
        modelControl.add_child(modelButton);
        actions.add_child(new St.Widget({style_class: 'ai-composer-spacer', x_expand: true}));
        actions.add_child(modelControl);

        this._send = new St.Button({label: '↑', style_class: 'ai-send', can_focus: true});
        this._send.connect('clicked', () => this._submitEntry(entry));
        entry.clutter_text.connect('activate', () => this._submitEntry(entry));
        actions.add_child(this._send);
        composer.add_child(actions);
        return composer;
    }

    setAccentColor(color) {
        this._modelAccentColor = color;
    }

    _openModelSelector() {
        if (this._disposed || this._modelDialog || this._modelSelectionInFlight)
            return;
        const dialog = new ModalDialog.ModalDialog({styleClass: 'ai-model-dialog', destroyOnClose: true});
        let refreshSourceId = 0;
        let loading = false;
        const stopRefresh = () => {
            if (refreshSourceId) {
                GLib.Source.remove(refreshSourceId);
                refreshSourceId = 0;
            }
        };
        this._modelDialog = dialog;
        dialog.connect('closed', () => {
            stopRefresh();
            if (this._modelDialog === dialog)
                this._modelDialog = null;
        });
        dialog.contentLayout.add_child(new St.Label({text: t('Модель для рабочей области'), style_class: 'ai-model-dialog-title'}));
        const description = new St.Label({text: t('Локальные модели Ollama и включённые API-модели. Выбор сохраняется для следующих задач.'), style_class: 'ai-model-dialog-description'});
        description.clutter_text.line_wrap = true;
        dialog.contentLayout.add_child(description);
        const scroll = new St.ScrollView({style_class: 'ai-model-dialog-scroll', x_expand: true});
        scroll.set_policy(St.PolicyType.NEVER, St.PolicyType.AUTOMATIC);
        const list = new St.BoxLayout({vertical: true, style_class: 'ai-model-dialog-list', x_expand: true});
        scroll.set_child(list);
        dialog.contentLayout.add_child(scroll);
        dialog.setButtons([
            {label: t('Обновить'), action: () => load()},
            {label: t('Закрыть'), action: () => dialog.close(), key: Clutter.KEY_Escape},
        ]);
        if (!dialog.open()) {
            this._modelDialog = null;
            dialog.destroy();
            return;
        }
        const alive = () => !this._disposed && this._modelDialog === dialog;
        const scheduleRefresh = () => {
            stopRefresh();
            if (!alive() || this._modelSelectionInFlight)
                return;
            refreshSourceId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1_500, () => {
                refreshSourceId = 0;
                load(false);
                return GLib.SOURCE_REMOVE;
            });
        };
        const message = text => {
            list.destroy_all_children();
            const label = new St.Label({text, style_class: 'ai-model-dialog-description'});
            label.clutter_text.line_wrap = true;
            list.add_child(label);
        };
        const showError = error => {
            if (!alive())
                return;
            const text = error?.code === 'workspace_model_busy'
                ? t('Дождитесь завершения текущей задачи или ответьте на запрос подтверждения.')
                : error?.code === 'api_key_required'
                    ? t('Ключ API недоступен. Введите его заново в настройках моделей.')
                : error?.code === 'model_not_available'
                    ? t('Эта модель больше недоступна для диалога. Обновите список.')
                    : t('Не удалось получить или выбрать модель. Проверьте подключение и настройки моделей.');
            message(text);
            const retry = new St.Button({label: t('Обновить список'), style_class: 'ai-model-dialog-retry', can_focus: true});
            retry.connect('clicked', () => load());
            list.add_child(retry);
        };
        const select = async name => {
            if (this._modelSelectionInFlight)
                return;
            stopRefresh();
            this._modelSelectionInFlight = true;
            this._setBusy(null, this._busy);
            message(t('Применяю выбранную модель…'));
            let refreshAfterSelection = false;
            try {
                const result = typeof this._runtime.selectWorkspaceModel === 'function'
                    ? await this._runtime.selectWorkspaceModel(name)
                    : await this._runtime.request('POST', '/v1/workspace/model/select', {name});
                this._modelSelectionGeneration++;
                this._baseModelPromptShown = false;
                if (this._disposed)
                    return;
                this._modelLabel.set_text(result.active_model_display_name ?? result.active_model);
                if (alive())
                    dialog.close();
                this._loadInferenceLifecycle();
            } catch (error) {
                refreshAfterSelection = error?.code === 'workspace_model_busy';
                showError(error);
            } finally {
                this._modelSelectionInFlight = false;
                if (!this._disposed)
                    this._setBusy(null, this._busy);
                if (refreshAfterSelection && alive())
                    scheduleRefresh();
            }
        };
        const load = async (showLoading = true, offset = 0) => {
            if (!alive() || loading || this._modelSelectionInFlight)
                return;
            loading = true;
            stopRefresh();
            if (showLoading)
                message(t('Получаю список моделей…'));
            try {
                const catalog = typeof this._runtime.workspaceModels === 'function'
                    ? await this._runtime.workspaceModels(offset)
                    : await this._runtime.request('POST', '/v1/workspace/models', offset ? {offset} : {});
                if (!alive())
                    return;
                this._modelLabel.set_text(catalog.active_model_display_name ?? catalog.active_model);
                const models = Array.isArray(catalog.models) ? catalog.models : [];
                const errors = Array.isArray(catalog.errors) ? catalog.errors : [];
                message(catalog.busy
                    ? t('Выбор станет доступен после завершения текущей задачи.')
                    : models.length ? t('Выберите модель для следующих запросов.')
                        : errors.length ? t('Не удалось проверить установленные модели. Обновите список.')
                            : t('Нет доступных моделей. Установите модель Ollama или включите API-модели в настройках.'));
                if (errors.length && models.length) {
                    const warning = new St.Label({
                        text: t`Не удалось проверить моделей: ${errors.length}. Остальные доступны.`,
                        style_class: 'ai-model-dialog-description',
                    });
                    warning.clutter_text.line_wrap = true;
                    list.add_child(warning);
                }
                for (const model of models) {
                    const selected = model.name === catalog.active_model;
                    const row = new St.Button({style_class: `ai-model-dialog-row${selected ? ' selected' : ''}`, can_focus: true, reactive: !catalog.busy});
                    if (selected && this._modelAccentColor)
                        row.set_style(`border-color: ${this._modelAccentColor};`);
                    const content = new St.BoxLayout({style_class: 'ai-model-dialog-row-content', x_expand: true});
                    const info = new St.BoxLayout({vertical: true, x_expand: true});
                    const label = new St.Label({text: model.display_name, style_class: 'ai-model-dialog-name'});
                    label.clutter_text.ellipsize = Pango.EllipsizeMode.END;
                    info.add_child(label);
                    info.add_child(new St.Label({text: `${selected ? t('Текущая модель · ') : ''}${model.provider === 'api' ? 'API' : `Ollama · ${formatBytes(model.size_bytes)}`}`, style_class: 'ai-model-dialog-meta'}));
                    content.add_child(info);
                    content.add_child(new St.Icon({icon_name: selected ? 'object-select-symbolic' : 'go-next-symbolic', style_class: 'ai-model-dialog-check'}));
                    row.set_child(content);
                    row.connect('clicked', () => select(model.name));
                    list.add_child(row);
                }
                if (offset > 0) {
                    const previous = new St.Button({label: t('‹ Предыдущие модели'), style_class: 'ai-model-dialog-retry', can_focus: true});
                    previous.connect('clicked', () => load(true, Math.max(0, offset - 30)));
                    list.add_child(previous);
                }
                if (catalog.next_offset !== null && catalog.next_offset !== undefined) {
                    const next = new St.Button({label: t('Следующие модели ›'), style_class: 'ai-model-dialog-retry', can_focus: true});
                    next.connect('clicked', () => load(true, catalog.next_offset));
                    list.add_child(next);
                }
                if (catalog.busy)
                    scheduleRefresh();
            } catch (error) {
                showError(error);
            } finally {
                loading = false;
            }
        };
        load();
    }

    async _submitEntry(entry) {
        const draft = entry.get_text().trim();
        if (this._busy || this._compressionBusy || this._modelSelectionInFlight || !this._attachments.canSubmit() || !this._activeDocument.canSubmit())
            return;
        const newAttachments = this._attachments.takeForSubmit();
        const newSourceName = this._attachments.sourceName();
        const attachments = newAttachments.length ? newAttachments : this._activeDocument.sources();
        if (!draft && !attachments.length)
            return;
        const text = draft || t('Кратко изложи содержимое вложенного файла.');
        this._setBusy(entry, true);
        try {
            const run = await this._runtime.workspaceSubmit(text, attachments);
            if (this._disposed)
                return;
            if (newAttachments.length) {
                this._activeDocument.activate(newAttachments[0].source_id, newSourceName);
                this._attachments.commitSubmitted();
            }
            this._append(this._user(text));
            entry.set_text('');
            this._workspaceRunId = run.run_id;
            this._rememberWorkspaceRun(run);
            this._workspacePollErrorShown = false;
            this._startWorkspacePolling(entry);
        } catch (error) {
            if (!this._disposed) {
                if (newAttachments.length) this._activeDocument.reconcile(newAttachments[0].source_id);
                else if (error?.code === 'ocr_source_unavailable') this._activeDocument.load();
                this._append(this._workspaceErrorNotice(this._friendlyError(error)));
                this._setBusy(entry, false);
            }
        }
    }

    async _loadWorkspace() {
        try {
            const [messages, runs] = await Promise.all([
                this._runtime.workspaceMessages(),
                this._runtime.workspaceRuns(100, false),
            ]);
            if (this._disposed)
                return;
            this._rememberWorkspaceRuns(runs.runs ?? []);
            const active = (runs.runs ?? []).find(run => !this._isTerminalStage(run.stage));
            this._workspaceRunId = active?.run_id ?? null;
            this._renderWorkspaceMessages(messages.messages ?? [], active);
            this._setBusy(this._entry, Boolean(active));
            if (active)
                this._startWorkspacePolling(null);
        } catch (error) {
            if (!this._disposed)
                this._append(this._workspaceErrorNotice(this._friendlyError(error)));
        }
    }

    _startWorkspacePolling(entry) {
        if (entry)
            this._workspaceEntry = entry;
        if (this._workspacePollSourceId)
            return;
        this._workspacePollSourceId = GLib.timeout_add(
            GLib.PRIORITY_DEFAULT,
            700,
            () => {
                if (this._disposed || !this._workspaceRunId) {
                    this._workspacePollSourceId = 0;
                    return GLib.SOURCE_REMOVE;
                }
                this._pollWorkspace();
                return GLib.SOURCE_CONTINUE;
            },
        );
        this._pollWorkspace();
    }

    async _pollWorkspace() {
        if (this._workspacePollInFlight || this._disposed || !this._workspaceRunId)
            return;
        this._workspacePollInFlight = true;
        try {
            const [run, messages] = await Promise.all([
                this._runtime.workspaceRun(this._workspaceRunId),
                this._runtime.workspaceMessages(),
            ]);
            if (this._disposed)
                return;
            this._rememberWorkspaceRun(run);
            this._workspacePollErrorShown = false;
            this._renderWorkspaceMessages(messages.messages ?? [], run);
            if (this._isTerminalStage(run.stage)) {
                this._workspaceRunId = null;
                if (this._workspacePollSourceId) {
                    GLib.Source.remove(this._workspacePollSourceId);
                    this._workspacePollSourceId = 0;
                }
                this._setBusy(this._workspaceEntry, false);
                this._workspaceEntry = null;
            }
        } catch (error) {
            if (!this._disposed && !this._workspacePollErrorShown) {
                this._workspacePollErrorShown = true;
                this._append(this._workspaceErrorNotice(
                    this._friendlyError(error),
                ));
            }
        } finally {
            this._workspacePollInFlight = false;
        }
    }

    _renderWorkspaceMessages(messages, run = null) {
        this._messages.destroy_all_children();
        for (const message of messages) {
            if (message.role === 'user') {
                this._messages.add_child(this._user(message.content));
                continue;
            }
            if (message.role === 'system' || message.kind === 'notice') {
                if (this._isWorkspaceErrorMessage(message)) {
                    this._messages.add_child(this._workspaceErrorNotice(message.content));
                    continue;
                }
                if (this._isBaseModelNotice(message)) {
                    this._revealBaseModelPrompt();
                    this._messages.add_child(this._workspaceModelNotice(
                        t('Для работы нужна базовая модель. Управление загрузкой находится в настройках.'),
                    ));
                } else {
                    this._messages.add_child(this._assistant(
                        message.content,
                        'ai-assistant-message ai-work-status',
                    ));
                }
                continue;
            }
            if (message.kind === 'task_result' && message.task_id) {
                if (this._isWorkspaceErrorMessage(message)) {
                    this._messages.add_child(this._workspaceErrorNotice(message.content));
                    continue;
                }
                const taskStage = run?.task_id === message.task_id
                    ? run.stage
                    : this._workspaceRunStages.get(message.task_id);
                this._messages.add_child(this._taskResult(
                    message.content,
                    message.task_id,
                    taskStage === 'completed',
                ));
                continue;
            }
            this._messages.add_child(this._assistant(message.content));
        }
        if (run && !this._isTerminalStage(run.stage)) {
            this._messages.add_child(this._assistant(
                run.stage_label || this._stageLabel(run.stage),
                'ai-assistant-message ai-work-status ai-pending',
            ));
            if (run.stage === 'awaiting_approval' && run.approval_request_id)
                this._messages.add_child(this._workspaceApprovalCard(run.approval_request_id));
        }
        this._scrollToBottom();
    }

    _taskResult(text, taskId, completed = false) {
        const card = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-task-result',
            x_expand: true,
        });
        card.add_child(this._assistant(text));
        if (completed && this._onTaskLedger) {
            const button = new St.Button({
                label: t('Открыть Task Ledger'),
                style_class: 'ai-task-ledger-button',
                x_align: Clutter.ActorAlign.START,
            });
            button.connect('clicked', () => this._onTaskLedger(taskId));
            card.add_child(button);
        }
        return card;
    }

    _rememberWorkspaceRun(run) {
        if (!run || typeof run !== 'object')
            return;
        if (run.task_id)
            this._workspaceRunStages.set(run.task_id, run.stage);
    }

    _rememberWorkspaceRuns(runs) {
        for (const run of runs)
            this._rememberWorkspaceRun(run);
    }

    _workspaceApprovalCard(approvalRequestId) {
        const card = new St.BoxLayout({style_class: 'ai-plan-actions'});
        const confirm = new St.Button({label: t('Подтвердить'), style_class: 'ai-plan-action'});
        const cancel = new St.Button({label: t('Отменить'), style_class: 'ai-plan-action ai-plan-cancel'});
        const respond = async confirmed => {
            confirm.reactive = false;
            cancel.reactive = false;
            try {
                await this._runtime.workspaceApproval(approvalRequestId, confirmed);
                this._startWorkspacePolling(this._workspaceEntry);
            } catch (error) {
                if (!this._disposed)
                    this._append(this._workspaceErrorNotice(this._friendlyError(error)));
            }
        };
        confirm.connect('clicked', () => respond(true));
        cancel.connect('clicked', () => respond(false));
        card.add_child(confirm);
        card.add_child(cancel);
        return card;
    }

    _scrollToBottom() {
        GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            if (!this._disposed) {
                const adjustment = this._scroll.get_vadjustment();
                adjustment.value = Math.max(
                    Number(adjustment.lower ?? 0),
                    Number(adjustment.upper ?? 0) - Number(adjustment.page_size ?? 0),
                );
            }
            return GLib.SOURCE_REMOVE;
        });
    }

    _isTerminalStage(stage) {
        return ['completed', 'failed', 'cancelled'].includes(stage);
    }

    _stageLabel(stage) {
        return {
            received: t('Запрос получен'),
            understanding: t('Понимаю запрос…'),
            planning: t('Создаю план…'),
            executing: t('Выполняю задачу…'),
            awaiting_approval: t('Ожидаю подтверждение…'),
            summarizing: t('Формирую итог…'),
        }[stage] ?? t('Обрабатываю запрос…');
    }

    _append(actor) {
        if (this._disposed)
            return;
        this._messages.add_child(actor);
        GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            if (!this._disposed) {
                const adjustment = this._scroll.get_vadjustment();
                adjustment.value = Math.max(
                    Number(adjustment.lower ?? 0),
                    Number(adjustment.upper ?? 0) - Number(adjustment.page_size ?? 0),
                );
            }
            return GLib.SOURCE_REMOVE;
        });
    }

    async _pollContextState() {
        if (this._disposed || this._contextPollInFlight) return;
        this._contextPollInFlight = true;
        try {
            const status = await this._runtime.request('POST', '/v1/workspace/context/status', {});
            if (this._disposed) return;
            this._compressionBusy = status.compression?.state === 'running';
            const failed = status.compression?.state === 'failed';
            this._contextNotice.text = this._compressionBusy
                ? t('Идёт сжатие контекста. Это может занять несколько минут.')
                : failed ? t('Не удалось сжать контекст. Прежняя история сохранена.') : '';
            this._contextNotice.visible = this._compressionBusy || failed;
            this._setBusy(null, this._busy);
        } catch (_) {
            // Keep a known reservation until the server confirms completion.
        } finally { this._contextPollInFlight = false; }
    }

    _setBusy(entry, busy) {
        this._busy = busy;
        const enabled = !busy && !this._compressionBusy && !this._modelSelectionInFlight;
        this._attachments.setBusy(!enabled);
        this._activeDocument.setBusy(!enabled);
        this._send.reactive = enabled && this._attachments.canSubmit() && this._activeDocument.canSubmit();
        this._attach.reactive = enabled && !this._attachments.hasAttachment() && !this._attachments.isBusy();
        this._modelButton.reactive = enabled;
        const target = entry ?? this._entry;
        if (target) {
            target.reactive = enabled;
            target.clutter_text.editable = enabled;
            target.clutter_text.activatable = enabled;
        }
        if (this._composer) {
            if (busy)
                this._composer.add_style_class_name('ai-composer-busy');
            else
                this._composer.remove_style_class_name('ai-composer-busy');
        }
    }

    _renderExecution(result) {
        const presentation = executionPresentation(result);
        if (presentation.kind === 'approval') {
            this._append(this._approvalCard(presentation.request));
            return;
        }
        this._append(this._assistant(presentation.text));
    }

    _approvalCard(request) {
        const card = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-plan-card',
            x_expand: true,
        });
        const presentation = approvalPresentation(request);
        card.add_child(this._assistant(presentation.title, 'ai-plan-title'));
        card.add_child(this._assistant(presentation.details, 'ai-plan-details'));

        const actions = new St.BoxLayout({style_class: 'ai-plan-actions'});
        const confirm = new St.Button({label: presentation.confirmLabel, style_class: 'ai-plan-action'});
        const cancel = new St.Button({label: presentation.cancelLabel, style_class: 'ai-plan-action ai-plan-cancel'});
        const respond = async confirmed => {
            confirm.reactive = false;
            cancel.reactive = false;
            try {
                const result = await this._runtime.respondToApproval(
                    request.approval_request_id,
                    confirmed,
                );
                if (!this._disposed)
                    this._renderExecution(result);
            } catch (error) {
                if (!this._disposed)
                    this._append(this._workspaceErrorNotice(this._friendlyError(error)));
            }
        };
        confirm.connect('clicked', () => respond(true));
        cancel.connect('clicked', () => respond(false));
        actions.add_child(confirm);
        actions.add_child(cancel);
        card.add_child(actions);
        return card;
    }

    _friendlyError(error) {
        return runtimeErrorMessage(error instanceof RuntimeRequestError ? error.code : null);
    }

    _workspaceModelNotice(text) {
        const card = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-workspace-model-note',
            x_expand: true,
        });
        const label = new St.Label({
            text,
            style_class: 'ai-workspace-model-note-text',
            x_expand: true,
        });
        label.clutter_text.line_wrap = true;
        label.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        card.add_child(label);
        if (this._onOpenSettings) {
            const open = new St.Button({
                label: t('Открыть каталог приложений'),
                style_class: 'ai-workspace-model-note-action',
                x_align: Clutter.ActorAlign.START,
            });
            open.connect('clicked', () => this._onOpenSettings());
            card.add_child(open);
        }
        return card;
    }

    _isWorkspaceErrorMessage(message) {
        if (!message || typeof message.content !== 'string')
            return false;
        return /ошибк|не удалось|error|failed|could not/i.test(message.content);
    }

    _workspaceErrorNotice(text) {
        const card = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-workspace-error-note',
            x_expand: true,
        });
        card.add_child(new St.Label({
            text: t('Ошибка'),
            style_class: 'ai-workspace-error-title',
        }));
        const body = new St.Label({
            text,
            style_class: 'ai-workspace-error-text',
            x_expand: true,
        });
        body.clutter_text.line_wrap = true;
        body.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        card.add_child(body);
        const ok = new St.Button({
            label: t('Хорошо'),
            style_class: 'ai-workspace-error-action',
            x_align: Clutter.ActorAlign.START,
        });
        ok.connect('clicked', () => card.destroy());
        card.add_child(ok);
        return card;
    }

});

const SettingsView = GObject.registerClass(
class SettingsView extends St.Widget {
    _init(runtime, extensionDir, settings) {
        super._init({
            style_class: 'ai-settings-view',
            layout_manager: new Clutter.BinLayout(),
            x_expand: true,
            y_expand: true,
        });
        this._runtime = runtime;
        this._extensionDir = extensionDir;
        this._settings = settings;
        this._softwareGeneration = 0;
        this._softwarePollSourceId = 0;
        this._softwarePollInFlight = false;
        this._modelSetupPollSourceId = 0;
        this._modelSetupPollInFlight = false;
        this._modelSetupActionInFlight = false;
        this._modelSetupActionError = null;
        this._modelSetupStatus = null;
        this._modelSetupContainer = null;
        this._softwareLaunchRequests = new Map();
        this.connect('destroy', () => this._stopSoftwarePolling());
        this._scroll = new St.ScrollView({
            style_class: 'ai-settings-scroll',
            x_expand: true,
            y_expand: true,
        });
        this._scroll.set_policy(St.PolicyType.NEVER, St.PolicyType.AUTOMATIC);
        this._scroll.set_overlay_scrollbars(false);
        this._lastSettingsScrollValue = 0;
        this._scroll.get_vadjustment().connect('notify::value', adjustment => {
            this._queueViewportRedraw();
            if (!this._settingsShortcut)
                return;
            const value = Number(adjustment.value ?? 0);
            const delta = value - this._lastSettingsScrollValue;
            this._lastSettingsScrollValue = value;
            if (Math.abs(delta) < 2)
                return;
            const visible = delta < 0 || value <= 2;
            this._settingsShortcut.reactive = visible;
            this._settingsShortcut.ease({
                opacity: visible ? 255 : 0,
                translation_y: visible ? 0 : -8,
                duration: 150,
                mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            });
        });
        this._content = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-settings-content',
            x_expand: true,
        });
        this._scroll.set_child(this._content);
        this.add_child(this._scroll);
        this._buildSettings();
    }

    _clearContent() {
        this._settingsShortcut = null;
        this._content.get_children().forEach(child => child.destroy());
        this._scroll.get_vadjustment().value = 0;
        this._lastSettingsScrollValue = 0;
    }

    _queueViewportRedraw() {
        for (const actor of [this._content, this._scroll, this, this.get_parent()]) {
            if (!actor)
                continue;
            actor.invalidate_paint_volume();
            actor.queue_redraw();
        }
    }

    _openApiModels() {
        this._stopSoftwarePolling();
        this._softwareGeneration += 1;
        this._clearContent();
        this._content.add_child(createApiSettings({
            runtime: this._runtime,
            onBack: () => this._buildSettings(),
        }));
        this._scroll.get_vadjustment().value = 0;
    }

    _openWebReader() {
        this._stopSoftwarePolling();
        this._softwareGeneration += 1;
        this._clearContent();
        this._content.add_child(createWebSettings({
            runtime: this._runtime,
            onBack: () => this._buildSettings(),
        }));
        this._scroll.get_vadjustment().value = 0;
    }

    _openOcrReader() {
        this._stopSoftwarePolling();
        this._softwareGeneration += 1;
        this._clearContent();
        this._content.add_child(createOcrSettings({
            runtime: this._runtime,
            onBack: () => this._buildSettings(),
            accentColor: ACCENT_COLORS.find(option => option.id === this._settings.get_string('accent-color'))?.color ?? null,
            chooseFile: async () => {
                const uri = await chooseLocalSecurityTarget(false, t('Выберите изображение или PDF'));
                if (!uri) return null;
                homeRelativePathFromUri(uri);
                return Gio.File.new_for_uri(uri).get_path();
            },
        }));
        this._scroll.get_vadjustment().value = 0;
    }

    _buildSettings() {
        this._stopSoftwarePolling();
        this._softwareGeneration += 1;
        this._clearContent();
        const header = new St.BoxLayout({style_class: 'ai-settings-hero', x_expand: true});
        const softwareShortcut = new St.Button({
            style_class: 'ai-software-shortcut',
            child: new St.Icon({icon_name: 'system-software-install-symbolic'}),
            can_focus: true,
            y_align: Clutter.ActorAlign.CENTER,
        });
        softwareShortcut.connect('clicked', () => this._openSoftware('library'));
        this._settingsShortcut = softwareShortcut;
        this._lastSettingsScrollValue = Number(this._scroll.get_vadjustment().value ?? 0);
        header.add_child(softwareShortcut);
        header.add_child(this._sectionHeading(
            t('Настройки'),
            t('Приложения и поведение панели.'),
            'AI-NATIVE LINUX',
        ));
        this._content.add_child(header);

        const language = this._card(t('Язык интерфейса'));
        const languageDetail = new St.Label({
            text: t('Выбор сохраняется. Тексты документов и ответы модели не переводятся.'),
            style_class: 'ai-settings-row-detail', x_expand: true,
        });
        languageDetail.clutter_text.line_wrap = true;
        language.add_child(languageDetail);
        for (const option of availableLanguages()) {
            const selected = option.code === currentLanguage();
            const button = new St.Button({
                label: `${selected ? '✓ ' : ''}${option.name}`,
                style_class: 'ai-settings-action', can_focus: true,
                accessible_name: option.name,
            });
            if (selected) button.add_style_pseudo_class('checked');
            button.connect('clicked', () => this._settings.set_string('interface-language', option.code));
            language.add_child(button);
        }
        this._content.add_child(language);

        const software = this._card(t('Приложения'));
        software.add_child(this._navigationRow(
            t('Каталог приложений'),
            t('Установка, удаление и управление загрузками'),
            t('Открыть ›'),
            () => this._openSoftware('catalog'),
        ));
        this._content.add_child(software);

        const models = this._card(t('Модели'));
        models.add_child(this._navigationRow(
            t('Локальные и API-модели'),
            t('Подключение сервиса, ключ и доступные модели'),
            t('Открыть ›'),
            () => this._openApiModels(),
        ));
        this._content.add_child(models);
        this._content.add_child(createContextSettings({runtime: this._runtime}));

        const documents = this._card(t('Документы'));
        documents.add_child(this._navigationRow(
            t('Распознавание текста'),
            t('Изображения, сканированные PDF и вопросы по документу'),
            t('Открыть ›'),
            () => this._openOcrReader(),
        ));
        this._content.add_child(documents);

        const web = this._card(t('Сайты'));
        web.add_child(this._navigationRow(
            t('Чтение публичных страниц'),
            t('Текст страницы, источник и вопросы модели'),
            t('Открыть ›'),
            () => this._openWebReader(),
        ));
        this._content.add_child(web);

        const notifications = this._card(t('Уведомления'));
        notifications.add_child(this._switchRow(
            t('Показывать уведомления'),
            t('События проверок, карантина и системных действий'),
            'notifications-enabled',
        ));
        this._content.add_child(notifications);

        const accent = this._card(t('Акцентный цвет'));
        const accentDescription = new St.Label({
            text: t('Цвет активных элементов панели'),
            style_class: 'ai-settings-row-detail',
            x_expand: true,
        });
        accentDescription.clutter_text.line_wrap = true;
        accent.add_child(accentDescription);
        this._accentSwatches = {};
        for (let index = 0; index < ACCENT_COLORS.length; index += 4) {
            const colorRow = new St.BoxLayout({style_class: 'ai-accent-color-row', x_expand: true});
            ACCENT_COLORS.slice(index, index + 4).forEach(option => {
                const swatch = new St.Button({
                    style_class: 'ai-accent-swatch',
                    can_focus: true,
                    accessible_name: option.label,
                    x_align: Clutter.ActorAlign.CENTER,
                    y_align: Clutter.ActorAlign.CENTER,
                });
                swatch.connect('clicked', () => this._setAccentColor(option.id));
                colorRow.add_child(swatch);
                this._accentSwatches[option.id] = swatch;
            });
            accent.add_child(colorRow);
        }
        const defaultColor = new St.Button({
            label: t('По умолчанию'),
            style_class: 'ai-accent-default',
            can_focus: true,
            x_align: Clutter.ActorAlign.START,
        });
        defaultColor.connect('clicked', () => this._setAccentColor('default'));
        accent.add_child(defaultColor);
        this._accentDefaultButton = defaultColor;
        this._updateAccentSelection();
        this._content.add_child(accent);
    }

    _setAccentColor(colorId) {
        this._settings.set_string('accent-color', colorId);
        this._updateAccentSelection();
    }

    _updateAccentSelection() {
        if (!this._accentSwatches)
            return;
        const selected = this._settings.get_string('accent-color');
        for (const option of ACCENT_COLORS) {
            const isSelected = selected === option.id;
            this._accentSwatches[option.id].set_style(
                `background-color: ${option.color}; border: 2px solid ${isSelected ? '#ffffff' : 'rgba(255, 255, 255, 0.2)'};`,
            );
        }
        this._accentDefaultButton?.remove_style_pseudo_class('checked');
        if (selected === 'default' || !ACCENT_COLORS.some(option => option.id === selected))
            this._accentDefaultButton?.add_style_pseudo_class('checked');
    }

    _openSoftware(initialSection = 'catalog') {
        this._stopSoftwarePolling();
        const generation = ++this._softwareGeneration;
        this._lastSoftwareSnapshotSignature = null;
        this._modelSetupContainer = null;
        this._modelSetupStatus = null;
        this._modelSetupActionError = null;
        this._clearContent();
        this._content.opacity = 0;

        const toolbar = new St.BoxLayout({style_class: 'ai-software-toolbar', x_expand: true});
        const back = new St.Button({
            style_class: 'ai-software-back',
            child: new St.Icon({icon_name: 'go-previous-symbolic'}),
            can_focus: true,
            y_align: Clutter.ActorAlign.CENTER,
        });
        back.connect('clicked', () => this._buildSettings());
        toolbar.add_child(back);
        toolbar.add_child(this._sectionHeading(t('Приложения'), '', 'SOFTWARE.MANAGER'));
        this._content.add_child(toolbar);

        const sections = new St.BoxLayout({style_class: 'ai-software-sections', x_expand: true});
        for (const [section, label] of [
            ['catalog', t('Каталог')],
            ['library', t('Библиотека')],
        ]) {
            const active = section === initialSection ||
                (section === 'library' && initialSection === 'backups');
            const button = new St.Button({
                label,
                style_class: `ai-software-section${active ? ' active' : ''}`,
                x_expand: true,
            });
            button.connect('clicked', () => this._openSoftware(section));
            sections.add_child(button);
        }
        this._content.add_child(sections);
        if (initialSection !== 'catalog')
            this._content.add_child(this._softwareLibrarySections(initialSection));
        const body = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-software-list',
            x_expand: true,
        });
        body.add_child(new St.Label({
            text: t('Подключение к модулю приложений…'),
            style_class: 'ai-software-empty',
        }));
        this._content.add_child(body);
        this._content.ease({
            opacity: 255,
            duration: 160,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
        });
        this._loadSoftwareSnapshot(body, initialSection, generation);
        this._softwarePollSourceId = GLib.timeout_add_seconds(
            GLib.PRIORITY_DEFAULT,
            2,
            () => {
                if (generation !== this._softwareGeneration) {
                    this._softwarePollSourceId = 0;
                    return GLib.SOURCE_REMOVE;
                }
                if (!this._softwarePollInFlight) {
                    this._softwarePollInFlight = true;
                    this._loadSoftwareSnapshot(body, initialSection, generation)
                        .finally(() => this._softwarePollInFlight = false);
                }
                return GLib.SOURCE_CONTINUE;
            },
        );
        if (initialSection === 'catalog') {
            this._refreshModelSetupStatus(generation);
            this._modelSetupPollSourceId = GLib.timeout_add_seconds(
                GLib.PRIORITY_DEFAULT,
                4,
                () => {
                    if (generation !== this._softwareGeneration) {
                        this._modelSetupPollSourceId = 0;
                        return GLib.SOURCE_REMOVE;
                    }
                    this._refreshModelSetupStatus(generation);
                    return GLib.SOURCE_CONTINUE;
                },
            );
        }
    }

    openSoftwareCatalog() {
        this._openSoftware('catalog');
    }

    _stopSoftwarePolling() {
        if (this._softwarePollSourceId) {
            GLib.Source.remove(this._softwarePollSourceId);
            this._softwarePollSourceId = 0;
        }
        if (this._modelSetupPollSourceId) {
            GLib.Source.remove(this._modelSetupPollSourceId);
            this._modelSetupPollSourceId = 0;
        }
        this._softwarePollInFlight = false;
        this._modelSetupPollInFlight = false;
    }

    async _refreshModelSetupStatus(generation) {
        if (this._modelSetupPollInFlight || generation !== this._softwareGeneration)
            return;
        this._modelSetupPollInFlight = true;
        try {
            const status = typeof this._runtime.inferenceStatus === 'function'
                ? await this._runtime.inferenceStatus()
                : await this._runtime.request('POST', '/v1/inference/status');
            if (generation !== this._softwareGeneration)
                return;
            this._modelSetupStatus = status;
            this._renderModelSetupCard(this._modelSetupContainer, status);
        } catch (_error) {
            if (generation !== this._softwareGeneration)
                return;
            this._modelSetupStatus = null;
            this._renderModelSetupCard(this._modelSetupContainer, null);
        } finally {
            this._modelSetupPollInFlight = false;
        }
    }

    async _loadSoftwareSnapshot(body, section, generation) {
        try {
            const snapshot = await this._runtime.softwareSnapshot();
            if (generation !== this._softwareGeneration)
                return;
            const signature = `${JSON.stringify(snapshot)}:${this._softwareShellSignature(snapshot)}`;
            if (signature !== this._lastSoftwareSnapshotSignature) {
                this._renderSoftwareSnapshot(body, section, snapshot);
                this._lastSoftwareSnapshotSignature = signature;
            }
        } catch (error) {
            if (generation !== this._softwareGeneration)
                return;
            this._lastSoftwareSnapshotSignature = null;
            body.get_children().forEach(child => child.destroy());
            if (section === 'catalog') {
                this._modelSetupContainer = new St.BoxLayout({
                    vertical: true,
                    style_class: 'ai-model-setup-container',
                    x_expand: true,
                });
                body.add_child(this._modelSetupContainer);
                this._renderModelSetupCard(this._modelSetupContainer, this._modelSetupStatus);
            }
            const message = error instanceof RuntimeRequestError
                ? t('Модуль приложений сейчас недоступен. Остальная панель продолжает работать.')
                : t('Не удалось прочитать каталог приложений.');
            body.add_child(new St.Label({text: message, style_class: 'ai-software-empty'}));
        }
    }

    _renderSoftwareSnapshot(body, section, snapshot) {
        body.get_children().forEach(child => child.destroy());
        const catalog = Array.isArray(snapshot?.catalog) ? snapshot.catalog : [];
        this._lastSoftwareCatalog = catalog;
        const tasks = Array.isArray(snapshot?.tasks) ? snapshot.tasks : [];
        const backups = Array.isArray(snapshot?.backups) ? snapshot.backups : [];
        const latestTasks = new Map();
        for (const task of tasks) {
            if (task && typeof task.application_id === 'string' &&
                !latestTasks.has(task.application_id))
                latestTasks.set(task.application_id, task);
        }
        if (section === 'backups') {
            const visibleBackups = backups.filter(backup =>
                !['reinstalling', 'restoring', 'restored'].includes(backup.state));
            if (visibleBackups.length === 0) {
                body.add_child(new St.Label({
                    text: t('Сохранённых бэкапов пока нет.'),
                    style_class: 'ai-software-empty',
                }));
                return;
            }
            visibleBackups.forEach(backup => body.add_child(this._backupRow(backup)));
            return;
        }
        const applications = section === 'library'
            ? catalog.filter(application => {
                const task = latestTasks.get(application.application_id);
                return task?.action === 'install' && task?.state === 'completed';
            })
            : catalog;
        if (section === 'catalog') {
            this._modelSetupContainer = new St.BoxLayout({
                vertical: true,
                style_class: 'ai-model-setup-container',
                x_expand: true,
            });
            body.add_child(this._modelSetupContainer);
            this._renderModelSetupCard(this._modelSetupContainer, this._modelSetupStatus);
        }
        if (applications.length === 0) {
            const empty = new St.Button({
                label: section === 'library'
                    ? t('В библиотеке пока пусто. Загляните в каталог — там есть что вам нужно.')
                    : t('Каталог пока недоступен.'),
                style_class: 'ai-software-empty-action',
            });
            if (section === 'library')
                empty.connect('clicked', () => this._openSoftware('catalog'));
            body.add_child(empty);
            return;
        }
        applications.forEach(application => {
            body.add_child(this._applicationRow(
                application,
                latestTasks.get(application.application_id),
                section,
            ));
        });
        this._queueViewportRedraw();
    }

    _renderModelSetupCard(container, status) {
        if (!container)
            return;
        container.destroy_all_children();
        const card = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-model-setup-card',
            x_expand: true,
        });
        card.add_child(new St.Label({
            text: t('Локальный ИИ'),
            style_class: 'ai-software-app-name',
        }));

        const provider = status?.provider;
        const qwen = Array.isArray(status?.models)
            ? status.models.find(model => model?.model_id === 'workspace.qwen')
            : null;
        let detail = t('Проверяем Ollama и модель Qwen…');
        let action = null;
        if (!status || !provider) {
            detail = t('Не удалось получить состояние локального ИИ. Повторите проверку.');
            action = {label: t('Повторить проверку'), kind: 'refresh'};
        } else if (provider.state !== 'ready') {
            const providerBusy = ['checking', 'starting', 'downloading', 'installing']
                .includes(provider.state);
            if (providerBusy) {
                const progress = Number.isInteger(provider.progress_percent)
                    ? ` · ${provider.progress_percent}%`
                    : '';
                detail = t`Устанавливаем Ollama${progress}…`;
            } else if (provider.installed === true) {
                detail = t('Ollama найдена, но её локальная служба пока не отвечает.');
                action = {label: t('Проверить снова'), kind: 'refresh'};
            } else if (provider.state === 'unsupported') {
                detail = t('Установка Ollama не поддерживается на этой системе.');
            } else {
                detail = provider.state === 'error'
                    ? t('Не удалось установить Ollama. Можно повторить попытку.')
                    : t('Для чата сначала установите Ollama.');
                action = {label: t('Установить Ollama'), kind: 'provider'};
            }
        } else if (!qwen) {
            detail = t('Ollama готова, но состояние Qwen получить не удалось.');
            action = {label: t('Повторить проверку'), kind: 'refresh'};
        } else if (qwen.effective_state === 'ready' || qwen.state === 'ready' ||
            qwen.installed === true) {
            detail = t('Ollama и Qwen 3.5 2B готовы к работе в чате.');
        } else if (['starting', 'downloading'].includes(qwen.effective_state ?? qwen.state)) {
            const progress = Number.isInteger(qwen.progress_percent)
                ? ` · ${qwen.progress_percent}%`
                : '';
            detail = t`Загружаем Qwen 3.5 2B${progress}…`;
        } else {
            detail = qwen.state === 'error'
                ? t('Не удалось загрузить Qwen. Можно повторить попытку.')
                : t('Ollama готова. Теперь установите базовую модель Qwen 3.5 2B.');
            action = {label: t('Установить Qwen 3.5 2B'), kind: 'model'};
        }

        const description = new St.Label({
            text: this._modelSetupActionError ?? detail,
            style_class: 'ai-software-app-description',
            x_expand: true,
        });
        description.clutter_text.line_wrap = true;
        description.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        card.add_child(description);

        if (action) {
            const button = new St.Button({
                label: this._modelSetupActionInFlight
                    ? t('Запускаем…')
                    : action.label,
                style_class: 'ai-software-install',
                x_align: Clutter.ActorAlign.START,
                reactive: !this._modelSetupActionInFlight,
            });
            button.connect('clicked', () => this._runModelSetupAction(action.kind, button));
            card.add_child(button);
        }
        container.add_child(card);
    }

    async _runModelSetupAction(kind, button) {
        if (this._modelSetupActionInFlight)
            return;
        const generation = this._softwareGeneration;
        this._modelSetupActionInFlight = true;
        this._modelSetupActionError = null;
        button.reactive = false;
        button.label = t('Запускаем…');
        try {
            if (kind === 'provider') {
                const provider = await this._runtime.respondToOllamaProvider('install');
                this._modelSetupStatus = {
                    ...(this._modelSetupStatus ?? {}),
                    provider,
                };
            } else if (kind === 'model') {
                const model = await this._runtime.respondToModel('workspace.qwen', 'download');
                const models = Array.isArray(this._modelSetupStatus?.models)
                    ? this._modelSetupStatus.models.filter(item => item?.model_id !== 'workspace.qwen')
                    : [];
                this._modelSetupStatus = {
                    ...(this._modelSetupStatus ?? {}),
                    models: [...models, model],
                };
            }
        } catch (_error) {
            this._modelSetupActionError = kind === 'provider'
                ? t('Не удалось запустить установку Ollama. Проверьте соединение и повторите.')
                : t('Не удалось запустить загрузку Qwen. Проверьте соединение и повторите.');
        } finally {
            this._modelSetupActionInFlight = false;
            if (generation === this._softwareGeneration) {
                this._renderModelSetupCard(this._modelSetupContainer, this._modelSetupStatus);
                this._refreshModelSetupStatus(generation);
            }
        }
    }

    _applicationRow(application, task, section) {
        const row = new St.BoxLayout({
            style_class: 'ai-software-app',
            x_expand: true,
        });
        row.add_child(this._softwareIcon(application));
        const info = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-software-app-info',
            x_expand: true,
        });
        const nameLine = new St.BoxLayout({style_class: 'ai-software-app-name-line'});
        nameLine.add_child(new St.Label({text: application.display_name, style_class: 'ai-software-app-name'}));
        const link = new St.Button({
            label: t('Официальный сайт ↗'),
            style_class: 'ai-software-link',
        });
        link.connect('clicked', () => {
            try {
                Gio.AppInfo.launch_default_for_uri(application.store_url, null);
            } catch (error) {
                logError(error, t('AI-native Linux: не удалось открыть официальный сайт'));
            }
        });
        nameLine.add_child(link);
        info.add_child(nameLine);
        const description = new St.Label({
            text: t(application.description),
            style_class: 'ai-software-app-description',
            x_expand: true,
        });
        description.clutter_text.line_wrap = true;
        info.add_child(description);
        info.add_child(new St.Label({text: 'Snapcraft', style_class: 'ai-software-source'}));
        row.add_child(info);
        row.add_child(this._softwareActions(application, task, section));
        return row;
    }

    _softwareActions(application, task, section) {
        const actions = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-software-app-actions',
            y_align: Clutter.ActorAlign.CENTER,
        });
        const add = (label, callback, extraClass = '') => {
            const button = new St.Button({
                label,
                style_class: `ai-software-install ${extraClass}`.trim(),
                can_focus: true,
            });
            button.connect('clicked', callback);
            actions.add_child(button);
        };
        if (!task || ['failed', 'canceled'].includes(task.state) ||
            (task.action === 'remove' && task.state === 'completed')) {
            add(t('Установить'), () => this._prepareInstall(application));
            return actions;
        }
        const completedInstall = task.action === 'install' && task.state === 'completed';
        const restoringFromBackup = completedInstall && task.install_source === 'backup' &&
            task.restore_state !== 'restored';
        if (!completedInstall || restoringFromBackup) {
            const stateLabel = new St.Label({
                text: this._softwareTransferLabel(task, section),
                style_class: 'ai-software-task-state',
                x_expand: true,
            });
            stateLabel.clutter_text.line_wrap = true;
            stateLabel.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
            actions.add_child(stateLabel);
        }
        if (task.requires_confirmation) {
            add(t('Подтвердить'), () => this._resumeSoftwareConfirmation(application, task));
            add(t('Отменить'), () => this._controlSoftware(task, 'cancel', section), 'secondary');
            return actions;
        }
        if (restoringFromBackup)
            return actions;
        if (completedInstall) {
            if (section === 'catalog') {
                add(t('Удалить'), () => this._prepareRemove(application), 'danger');
                return actions;
            }
            const runtime = this._softwareRuntime(application);
            this._ensureSoftwareFavorite(application, task, runtime.app);
            const runtimeLabel = new St.Label({
                text: task.install_source === 'backup' && runtime.label === t('Установлено')
                    ? t('Установлено из бэкапа')
                    : runtime.label,
                style_class: 'ai-software-runtime-state',
                x_expand: true,
            });
            runtimeLabel.clutter_text.line_wrap = true;
            actions.insert_child_at_index(runtimeLabel, 0);
            if (runtime.canClose)
                add(t('Закрыть'), () => this._closeSoftwareApplication(application, section));
            else
                add(runtime.failed ? t('Повторить') : t('Запустить'),
                    () => this._launchSoftwareApplication(application, section));
            if (runtime.app && !this._isSoftwareFavorite(runtime.app.get_id()))
                add(t('Закрепить'), () => this._pinSoftwareApplication(runtime.app, section), 'secondary');
            add(t('Удалить'), () => this._prepareRemove(application), 'danger');
            return actions;
        }
        if (task.can_pause)
            add(t('Пауза'), () => this._controlSoftware(task, 'pause', section));
        if (task.can_resume)
            add(t('Продолжить'), () => this._controlSoftware(task, 'resume', section));
        if (task.can_cancel)
            add(t('Отменить'), () => this._controlSoftware(task, 'cancel', section), 'secondary');
        return actions;
    }

    _softwareShellApp(application) {
        const ids = Array.isArray(application.desktop_ids)
            ? application.desktop_ids.filter(id => typeof id === 'string')
            : [];
        for (const candidate of [
            ...ids,
            `${application.package_name}.desktop`,
            `${application.package_name}_${application.package_name}.desktop`,
        ]) {
            const app = Shell.AppSystem.get_default().lookup_app(candidate);
            if (app)
                return app;
        }
        return null;
    }

    _softwareRuntime(application) {
        const app = this._softwareShellApp(application);
        const state = app?.get_state();
        if (state === Shell.AppState.RUNNING)
            this._softwareLaunchRequests.delete(application.application_id);
        const requestedAt = this._softwareLaunchRequests.get(application.application_id);
        const pending = requestedAt !== undefined &&
            (GLib.get_monotonic_time() - requestedAt) <
                SOFTWARE_LAUNCH_TIMEOUT_SECONDS * 1_000_000;
        const failed = requestedAt !== undefined && !pending && state !== Shell.AppState.RUNNING;
        if (!app)
            return {app: null, label: t('Ярлык приложения не найден'), canClose: false, failed: false};
        if (state === Shell.AppState.RUNNING)
            return {app, label: t('Запущено'), canClose: true, failed: false};
        if (state === Shell.AppState.STARTING || pending)
            return {app, label: t('Запускается'), canClose: false, failed: false};
        return {
            app,
            label: failed ? t('Не удалось запустить') : t('Установлено'),
            canClose: false,
            failed,
        };
    }

    _softwareShellSignature(snapshot) {
        const catalog = Array.isArray(snapshot?.catalog) ? snapshot.catalog : [];
        return catalog.map(application => {
            const runtime = this._softwareRuntime(application);
            return `${application.application_id}:${runtime.label}`;
        }).join('|');
    }

    _launchSoftwareApplication(application, section) {
        const app = this._softwareShellApp(application);
        if (!app) {
            this._showSoftwareError(t('GNOME не нашёл ярлык установленного приложения.'));
            return;
        }
        try {
            this._softwareLaunchRequests.set(application.application_id, GLib.get_monotonic_time());
            app.activate();
            this._openSoftware(section);
        } catch (error) {
            this._softwareLaunchRequests.set(
                application.application_id,
                GLib.get_monotonic_time() -
                    (SOFTWARE_LAUNCH_TIMEOUT_SECONDS + 1) * 1_000_000,
            );
            logError(error, t('AI-native Linux: запуск приложения завершился ошибкой'));
            this._openSoftware(section);
        }
    }

    _closeSoftwareApplication(application, section) {
        const app = this._softwareShellApp(application);
        if (!app)
            return;
        try {
            app.request_quit();
        } catch (error) {
            logError(error, t('AI-native Linux: не удалось закрыть приложение'));
        }
        this._softwareLaunchRequests.delete(application.application_id);
        this._openSoftware(section);
    }

    _isSoftwareFavorite(desktopId) {
        return AppFavorites.getAppFavorites().isFavorite(desktopId);
    }

    _pinSoftwareApplication(app, section) {
        try {
            AppFavorites.getAppFavorites().addFavorite(app.get_id());
        } catch (error) {
            logError(error, t('AI-native Linux: не удалось закрепить приложение'));
        }
        this._openSoftware(section);
    }

    _ensureSoftwareFavorite(application, task, app) {
        const selected = task.preferences?.selected_options;
        if (!app || !Array.isArray(selected) || !selected.includes('pin_to_gnome'))
            return;
        if (!this._isSoftwareFavorite(app.get_id())) {
            try {
                AppFavorites.getAppFavorites().addFavorite(app.get_id());
            } catch (error) {
                logError(error, t`AI-native Linux: не удалось закрепить ${application.application_id}`);
            }
        }
    }

    _softwareTransferLabel(task, section) {
        const parts = [this._softwareTaskLabel(task, section)];
        const transferring = task.state === 'running' && task.phase === 'downloading';
        if (transferring && Number.isInteger(task.download_speed_bps) && task.download_speed_bps > 0)
            parts.push(t`${this._formatSoftwareRate(task.download_speed_bps)}/с`);
        if (transferring && Number.isInteger(task.eta_seconds) && task.eta_seconds > 0)
            parts.push(`≈ ${this._formatSoftwareEta(task.eta_seconds)}`);
        else if (transferring)
            parts.push(t('расчёт времени…'));
        return parts.join(' · ');
    }

    _formatSoftwareRate(bytes) {
        if (bytes >= 1024 * 1024)
            return t`${(bytes / (1024 * 1024)).toFixed(1)} МБ`;
        if (bytes >= 1024)
            return t`${Math.round(bytes / 1024)} КБ`;
        return t`${bytes} Б`;
    }

    _formatSoftwareEta(seconds) {
        if (seconds < 60)
            return t`${seconds} сек.`;
        const minutes = Math.ceil(seconds / 60);
        if (minutes < 60)
            return t`${minutes} мин.`;
        const hours = Math.floor(minutes / 60);
        return t`${hours} ч. ${minutes % 60} мин.`;
    }

    _prepareInstall(application) {
        let pinToGnome = true;
        const pinToggle = new St.Button({
            label: t('✓  Закрепить в панели GNOME'),
            style_class: 'ai-software-option checked',
            toggle_mode: true,
            checked: true,
            can_focus: true,
        });
        pinToggle.connect('notify::checked', () => {
            pinToGnome = pinToggle.checked;
            pinToggle.label = pinToGnome
                ? t('✓  Закрепить в панели GNOME')
                : t('Не закреплять в панели GNOME');
            pinToggle.set_style_class_name(
                `ai-software-option${pinToGnome ? ' checked' : ''}`,
            );
        });
        this._showSoftwareConfirmation({
            title: t`Установить ${application.display_name}?`,
            details: [
                t('Источник: Snapcraft'),
                t`Канал: ${application.channel ?? 'stable'}`,
                t('Язык: системный'),
                t('Расположение: стандартное для Snap'),
            ],
            extra: pinToggle,
            confirmLabel: t('Установить'),
            onCancel: () => this._openSoftware('catalog'),
            onConfirm: async () => {
                try {
                    const result = await this._runtime.softwarePrepare({
                        action: 'install',
                        application_id: application.application_id,
                        locale: 'system',
                        install_location: 'default',
                        selected_options: pinToGnome ? ['pin_to_gnome'] : [],
                    });
                    await this._runtime.softwareRespond(
                        result.task.task_id,
                        true,
                        'install',
                        false,
                    );
                    this._openSoftware('catalog');
                } catch (error) {
                    this._showSoftwareError(t('Не удалось начать установку.'));
                }
            },
        });
    }

    _showInstallConfirmation(application, task) {
        this._showSoftwareConfirmation({
            title: t`Установить ${application.display_name}?`,
            details: [
                t('Источник: Snapcraft'),
                t`Канал: ${application.channel ?? 'stable'}`,
                t('Язык: системный'),
                t('Расположение: стандартное для Snap'),
            ],
            confirmLabel: t('Установить'),
            onCancel: () => this._respondSoftware(task, false, 'catalog'),
            onConfirm: () => this._respondSoftware(task, true, 'catalog'),
        });
    }

    _prepareRemove(application) {
        let createBackup = true;
        const backupToggle = new St.Button({
            label: t('✓  Сохранить бэкап данных приложения'),
            style_class: 'ai-software-option checked',
            toggle_mode: true,
            checked: true,
            can_focus: true,
        });
        backupToggle.connect('notify::checked', () => {
            createBackup = backupToggle.checked;
            backupToggle.label = createBackup
                ? t('✓  Сохранить бэкап данных приложения')
                : t('Не сохранять бэкап данных приложения');
            backupToggle.set_style_class_name(
                `ai-software-option${createBackup ? ' checked' : ''}`,
            );
        });
        this._showSoftwareConfirmation({
            title: t`Удалить ${application.display_name}?`,
            details: [t('Приложение будет удалено через snapd.')],
            extra: backupToggle,
            confirmLabel: t('Удалить'),
            destructive: true,
            onCancel: () => this._openSoftware('library'),
            onConfirm: async () => {
                try {
                    const result = await this._runtime.softwarePrepare({
                        action: 'remove',
                        application_id: application.application_id,
                        create_backup: createBackup,
                    });
                    const staged = await this._runtime.softwareRespond(
                        result.task.task_id,
                        true,
                        result.task.action,
                        result.task.requires_final_confirmation,
                    );
                    this._showFinalRemovalConfirmation(application, staged.task);
                } catch (_error) {
                    this._showSoftwareError(t('Не удалось подготовить удаление.'));
                }
            },
        });
    }

    _showFinalRemovalConfirmation(application, task) {
        const backup = task.removal_preferences?.create_backup === true
            ? t('Бэкап будет сохранён.')
            : t('Бэкап не будет создан.');
        this._showSoftwareConfirmation({
            title: t`Вы точно хотите удалить ${application.display_name}?`,
            details: [backup, t('После подтверждения начнётся системная операция.')],
            confirmLabel: t('Да, удалить'),
            destructive: true,
            onCancel: () => this._respondSoftware(task, false, 'library'),
            onConfirm: () => this._respondSoftware(task, true, 'library'),
        });
    }

    _resumeSoftwareConfirmation(application, task) {
        if (task.action === 'remove' && task.requires_final_confirmation)
            this._showFinalRemovalConfirmation(application, task);
        else if (task.action === 'remove') {
            const backup = task.removal_preferences?.create_backup === true
                ? t('Бэкап данных будет сохранён.')
                : t('Бэкап данных создавать не будем.');
            this._showSoftwareConfirmation({
                title: t`Удалить ${application.display_name}?`,
                details: [backup],
                confirmLabel: t('Удалить'),
                destructive: true,
                onCancel: () => this._respondSoftware(task, false, 'library'),
                onConfirm: () => this._respondSoftware(task, true, 'library'),
            });
        }
        else
            this._showInstallConfirmation(application, task);
    }

    _showSoftwareConfirmation({
        title,
        details,
        confirmLabel,
        onCancel,
        onConfirm,
        extra = null,
        destructive = false,
    }) {
        this._stopSoftwarePolling();
        this._softwareGeneration += 1;
        this._clearContent();
        const card = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-software-confirmation',
            x_expand: true,
        });
        card.add_child(new St.Label({text: title, style_class: 'ai-software-confirmation-title'}));
        for (const detail of details)
            card.add_child(new St.Label({text: detail, style_class: 'ai-software-confirmation-detail'}));
        if (extra)
            card.add_child(extra);
        const buttons = new St.BoxLayout({style_class: 'ai-software-confirmation-actions'});
        const cancel = new St.Button({label: t('Отмена'), style_class: 'ai-software-confirm-cancel'});
        const confirm = new St.Button({
            label: confirmLabel,
            style_class: `ai-software-confirm${destructive ? ' danger' : ''}`,
        });
        cancel.connect('clicked', onCancel);
        confirm.connect('clicked', async () => {
            cancel.reactive = false;
            confirm.reactive = false;
            await onConfirm();
        });
        buttons.add_child(cancel);
        buttons.add_child(new St.Widget({x_expand: true}));
        buttons.add_child(confirm);
        card.add_child(buttons);
        this._content.add_child(card);
        card.opacity = 0;
        card.set_scale(0.97, 0.97);
        card.ease({
            opacity: 255,
            scale_x: 1,
            scale_y: 1,
            duration: 170,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
        });
    }

    async _respondSoftware(task, confirmed, section) {
        try {
            const result = await this._runtime.softwareRespond(
                task.task_id,
                confirmed,
                task.action,
                task.requires_final_confirmation,
            );
            if (result.task?.requires_final_confirmation) {
                const application = this._softwareApplicationForTask(task);
                if (application)
                    this._showFinalRemovalConfirmation(application, result.task);
                else
                    this._openSoftware(section);
                return;
            }
            this._openSoftware(section);
        } catch (_error) {
            this._showSoftwareError(t('Не удалось выполнить подтверждённое действие.'));
        }
    }

    async _controlSoftware(task, action, section) {
        try {
            await this._runtime.softwareControl(task.task_id, action);
            this._openSoftware(section);
        } catch (_error) {
            this._showSoftwareError(t('Действие сейчас недоступно для этой задачи.'));
        }
    }

    _softwareApplicationForTask(task) {
        return this._lastSoftwareCatalog?.find(
            application => application.application_id === task.application_id,
        ) ?? null;
    }

    _showSoftwareError(message) {
        this._stopSoftwarePolling();
        this._softwareGeneration += 1;
        this._clearContent();
        const card = new St.BoxLayout({vertical: true, style_class: 'ai-software-confirmation'});
        card.add_child(new St.Label({text: t('Ошибка приложений'), style_class: 'ai-software-confirmation-title'}));
        card.add_child(new St.Label({text: message, style_class: 'ai-software-confirmation-detail'}));
        const back = new St.Button({label: t('Вернуться в библиотеку'), style_class: 'ai-software-confirm'});
        back.connect('clicked', () => this._openSoftware('library'));
        card.add_child(back);
        this._content.add_child(card);
    }

    _softwareTaskLabel(task, section) {
        if (!task)
            return section === 'library' ? t('Установлено') : t('Установить');
        if (task.install_source === 'backup') {
            if (task.restore_state === 'restoring')
                return t('Восстановление данных');
            if (task.restore_state === 'restored')
                return t('Установлено из бэкапа');
            if (Number.isInteger(task.progress_percent) && task.state !== 'completed')
                return t`Установка из бэкапа · ${task.progress_percent}%`;
            return t('Установка из бэкапа');
        }
        if (Number.isInteger(task.progress_percent) &&
            !['completed', 'failed', 'canceled'].includes(task.state))
            return `${task.progress_percent}%`;
        const labels = {
            paused: t('На паузе'),
            waiting_for_network: t('Нет сети'),
            retry_wait: t('Ожидание сети'),
            completed: task.action === 'remove' ? t('Удалено') : t('Установлено'),
            failed: t('Ошибка'),
            canceled: t('Отменено'),
        };
        return labels[task.state] ?? t('В очереди');
    }

    _backupRow(backup) {
        const row = new St.BoxLayout({
            style_class: 'ai-software-app',
            x_expand: true,
        });
        row.add_child(this._softwareIcon(backup.application_id));
        const info = new St.BoxLayout({vertical: true, x_expand: true});
        info.add_child(new St.Label({text: backup.display_name, style_class: 'ai-software-app-name'}));
        const days = Number.isInteger(backup.remaining_days)
            ? t`До удаления: ${backup.remaining_days} дн.`
            : t('Срок хранения не определён');
        info.add_child(new St.Label({text: days, style_class: 'ai-software-app-description'}));
        row.add_child(info);
        const restore = new St.Button({
            label: t('Восстановить'),
            style_class: 'ai-software-install',
            reactive: backup.state === 'available',
            can_focus: backup.state === 'available',
            y_align: Clutter.ActorAlign.CENTER,
        });
        restore.connect('clicked', () => this._prepareRestore(backup));
        row.add_child(restore);
        return row;
    }

    _prepareRestore(backup) {
        this._showSoftwareConfirmation({
            title: t`Восстановить ${backup.display_name}?`,
            details: [
                t('Приложение будет заново установлено через Snapcraft.'),
                t('После установки snapd восстановит данные из выбранного бэкапа.'),
            ],
            confirmLabel: t('Восстановить'),
            onCancel: () => this._openSoftware('backups'),
            onConfirm: async () => {
                try {
                    await this._runtime.softwareRestore(backup.backup_id);
                    this._openSoftware('catalog');
                } catch (error) {
                    this._showSoftwareError(t('Не удалось начать восстановление из бэкапа.'));
                }
            },
        });
    }

    _softwareLibrarySections(activeSection) {
        const sections = new St.BoxLayout({style_class: 'ai-software-library-sections'});
        for (const [section, label] of [['library', t('Установленные')], ['backups', t('Бэкапы')]]) {
            const button = new St.Button({
                label,
                style_class: `ai-software-library-section${section === activeSection ? ' active' : ''}`,
            });
            button.connect('clicked', () => this._openSoftware(section));
            sections.add_child(button);
        }
        return sections;
    }

    _softwareIcon(applicationOrId) {
        const application = typeof applicationOrId === 'object'
            ? applicationOrId
            : this._lastSoftwareCatalog?.find(
                item => item.application_id === applicationOrId,
            );
        const applicationId = application?.application_id ?? applicationOrId;
        const assetName = SOFTWARE_ICON_ASSETS[applicationId];
        const box = new St.Widget({
            style_class: 'ai-software-icon',
            layout_manager: new Clutter.BinLayout(),
            y_align: Clutter.ActorAlign.CENTER,
        });
        let icon;
        // Keep catalog artwork consistent before and after an app is installed.
        // GNOME's desktop icon remains the fallback for unknown catalog entries.
        const file = assetName && this._extensionDir
            ? this._extensionDir
                .get_child('assets')
                .get_child('software-icons')
                .get_child(assetName)
            : null;
        if (file?.query_exists(null)) {
            icon = new St.Icon({
                gicon: new Gio.FileIcon({file}),
                style_class: 'ai-software-logo',
            });
        } else {
            const shellApp = application ? this._softwareShellApp(application) : null;
            icon = shellApp
                ? shellApp.create_icon_texture(32)
                : new St.Icon({
                    icon_name: 'application-x-executable-symbolic',
                    style_class: 'ai-software-logo',
                });
        }
        box.add_child(icon);
        return box;
    }

    _sectionHeading(title, subtitle, kicker = '') {
        const heading = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-settings-heading',
            x_expand: true,
        });
        if (kicker)
            heading.add_child(new St.Label({text: kicker, style_class: 'ai-settings-heading-kicker'}));
        heading.add_child(new St.Label({text: title, style_class: 'ai-settings-heading-title'}));
        if (!subtitle)
            return heading;
        const description = new St.Label({
            text: subtitle,
            style_class: 'ai-settings-heading-subtitle',
            x_expand: true,
        });
        description.clutter_text.line_wrap = true;
        heading.add_child(description);
        return heading;
    }

    _card(title) {
        const card = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-settings-card',
            x_expand: true,
        });
        card.add_child(new St.Label({text: title, style_class: 'ai-settings-card-title'}));
        return card;
    }

    _navigationRow(title, detail, status, callback) {
        const button = new St.Button({
            style_class: 'ai-settings-navigation-row',
            x_expand: true,
            can_focus: true,
        });
        button.set_child(this._row(title, detail, status, 'connected'));
        button.connect('clicked', callback);
        return button;
    }

    _row(title, detail, status, statusClass, actionLabel = null) {
        const row = new St.BoxLayout({style_class: 'ai-settings-row', x_expand: true});
        const info = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-settings-row-info',
            x_expand: true,
        });
        info.add_child(new St.Label({text: title, style_class: 'ai-settings-row-title'}));
        const detailLabel = new St.Label({
            text: detail,
            style_class: 'ai-settings-row-detail',
            x_expand: true,
        });
        detailLabel.clutter_text.line_wrap = true;
        info.add_child(detailLabel);
        row.add_child(info);
        row.add_child(new St.Label({
            text: status,
            style_class: `ai-settings-status ai-settings-status-${statusClass}`,
        }));
        if (actionLabel) {
            const action = new St.Button({
                label: actionLabel,
                style_class: 'ai-settings-action',
            });
            row.add_child(action);
        }
        return row;
    }

    _switchRow(title, detail, key) {
        const row = new St.BoxLayout({style_class: 'ai-settings-row', x_expand: true});
        const info = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-settings-row-info',
            x_expand: true,
        });
        info.add_child(new St.Label({text: title, style_class: 'ai-settings-row-title'}));
        const detailLabel = new St.Label({
            text: detail,
            style_class: 'ai-settings-row-detail',
            x_expand: true,
        });
        detailLabel.clutter_text.line_wrap = true;
        info.add_child(detailLabel);
        row.add_child(info);

        const toggle = new St.Button({
            style_class: 'toggle-switch ai-settings-switch',
            toggle_mode: true,
            checked: this._settings.get_boolean(key),
            can_focus: true,
            accessible_name: title,
        });
        toggle.connect('notify::checked', () => {
            this._settings.set_boolean(key, toggle.checked);
        });
        row.add_child(toggle);
        return row;
    }
});

function sidebarLabel(text, styleClass, options = {}) {
    const params = {
        text,
        style_class: styleClass,
        x_expand: options.x_expand ?? false,
        y_expand: options.y_expand ?? false,
    };
    if (options.x_align !== undefined)
        params.x_align = options.x_align;
    if (options.y_align !== undefined)
        params.y_align = options.y_align;
    const label = new St.Label(params);
    if (options.wrap) {
        label.clutter_text.line_wrap = true;
        label.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        label.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
    }
    if (options.ellipsize) {
        label.clutter_text.single_line_mode = true;
        label.clutter_text.ellipsize = Pango.EllipsizeMode.END;
    }
    return label;
}

function metricRow(label, value, extraClass = '') {
    const row = new St.BoxLayout({
        style_class: `ai-sidebar-metric-row ${extraClass}`.trim(),
        x_expand: true,
    });
    row.add_child(sidebarLabel(label, 'ai-sidebar-metric-label', {x_expand: true, ellipsize: true}));
    row.add_child(sidebarLabel(value, 'ai-sidebar-metric-value'));
    return row;
}

function processRow(name, cpu, memory) {
    const row = new St.BoxLayout({style_class: 'ai-process-row', x_expand: true});
    row.add_child(sidebarLabel(`${name}:`, 'ai-process-name', {x_expand: true, ellipsize: true}));
    row.add_child(sidebarLabel(cpu, 'ai-process-cpu ai-process-column-cpu'));
    row.add_child(sidebarLabel(memory, 'ai-process-memory ai-process-column-memory'));
    return row;
}

function metricBlock(title, value, detail, extraClass = '') {
    const block = new St.BoxLayout({
        vertical: true,
        style_class: `ai-metric-block ${extraClass}`.trim(),
        x_align: Clutter.ActorAlign.CENTER,
    });
    const ring = createMetricRing(value);
    block.add_child(ring);
    block.add_child(sidebarLabel(title, 'ai-metric-title'));
    const detailLabel = sidebarLabel(detail, 'ai-metric-detail', {wrap: true});
    block.add_child(detailLabel);
    block.setMetric = (nextValue, nextDetail) => {
        ring.setMetric(nextValue);
        detailLabel.set_text(nextDetail);
    };
    return block;
}

function notifyUser(title, message) {
    if (notificationSettings && !notificationSettings.get_boolean('notifications-enabled'))
        return;
    if (typeof Main.notify === 'function')
        Main.notify(title, message);
    else
        log(`AI-native Linux: ${title}: ${message}`);
}

function unpackPortalValue(value) {
    return value instanceof GLib.Variant ? value.deep_unpack() : value;
}

function chooseLocalSecurityTarget(directory = false, title = null, attachmentFilter = false) {
    return new Promise((resolve, reject) => {
        const token = `security_${GLib.uuid_string_random().replaceAll('-', '_')}`;
        const sender = Gio.DBus.session.get_unique_name()
            .replace(/^:/, '')
            .replaceAll('.', '_');
        const expectedPath = `${PORTAL_OBJECT_PATH}/request/${sender}/${token}`;
        let completed = false;
        const finish = (callback, value) => {
            if (completed)
                return;
            completed = true;
            Gio.DBus.session.signal_unsubscribe(subscriptionId);
            callback(value);
        };
        const subscriptionId = Gio.DBus.session.signal_subscribe(
            PORTAL_BUS_NAME,
            PORTAL_REQUEST,
            'Response',
            expectedPath,
            null,
            Gio.DBusSignalFlags.NONE,
            (_connection, _senderName, _objectPath, _interfaceName, _signalName, parameters) => {
                const [response, rawResults] = parameters.deep_unpack();
                if (response !== 0) {
                    finish(resolve, null);
                    return;
                }
                const uris = unpackPortalValue(rawResults.uris);
                const uri = Array.isArray(uris) ? uris[0] : null;
                finish(resolve, typeof uri === 'string' ? uri : null);
            },
        );
        const options = {
            handle_token: new GLib.Variant('s', token),
            multiple: new GLib.Variant('b', false),
            directory: new GLib.Variant('b', directory),
            modal: new GLib.Variant('b', false),
            accept_label: new GLib.Variant('s', directory ? t('Выбрать папку') : t('Выбрать файл')),
        };
        if (attachmentFilter) {
            options.filters = new GLib.Variant('a(sa(us))', [['PDF, PNG, JPEG, TXT, MD', [
                [1, 'image/png'], [1, 'image/jpeg'], [1, 'application/pdf'],
                [1, 'text/plain'], [1, 'text/markdown'],
                [0, '*.png'], [0, '*.PNG'], [0, '*.jpg'], [0, '*.JPG'],
                [0, '*.jpeg'], [0, '*.JPEG'], [0, '*.pdf'], [0, '*.PDF'],
                [0, '*.txt'], [0, '*.TXT'], [0, '*.md'], [0, '*.MD'],
            ]]]);
        }
        Gio.DBus.session.call(
            PORTAL_BUS_NAME,
            PORTAL_OBJECT_PATH,
            PORTAL_FILE_CHOOSER,
            'OpenFile',
            new GLib.Variant('(ssa{sv})', [
                '',
                title ?? (directory ? t('Выберите папку для проверки') : t('Выберите файл для проверки')),
                options,
            ]),
            new GLib.VariantType('(o)'),
            Gio.DBusCallFlags.NONE,
            -1,
            null,
            (connection, result) => {
                try {
                    const [requestPath] = connection.call_finish(result).deep_unpack();
                    if (requestPath !== expectedPath)
                        finish(reject, new Error('unexpected_portal_request_path'));
                } catch (error) {
                    finish(reject, error);
                }
            },
        );
    });
}

function homeRelativePathFromUri(uri) {
    if (typeof uri !== 'string' || !uri.startsWith('file://'))
        throw new Error('unsupported_security_uri');
    const selected = Gio.File.new_for_uri(uri).get_path();
    if (!selected)
        throw new Error('unsupported_security_uri');
    const home = GLib.canonicalize_filename(GLib.get_home_dir(), null);
    const path = GLib.canonicalize_filename(selected, null);
    const prefix = home.endsWith('/') ? home : `${home}/`;
    if (!path.startsWith(prefix))
        throw new Error('security_target_outside_home');
    const relative = path.slice(prefix.length);
    if (!relative || relative.split('/').some(part => !part || part === '.' || part === '..'))
        throw new Error('invalid_security_target');
    return relative;
}

function launchSystemApp(argv) {
    try {
        Gio.Subprocess.new(argv, Gio.SubprocessFlags.NONE);
        return true;
    } catch (error) {
        logError(error, t`AI-native Linux: не удалось запустить ${argv[0]}`);
        return false;
    }
}

function launchUpdateManager() {
    return launchSystemApp(['update-manager']) ||
        launchSystemApp(['gnome-software', '--mode=updates']);
}

function cpuColor(value) {
    if (value >= 80)
        return [0.92, 0.27, 0.24, 1.0];
    if (value >= 60)
        return [0.96, 0.55, 0.18, 1.0];
    if (value >= 40)
        return [0.92, 0.78, 0.24, 1.0];
    return [0.42, 0.78, 0.45, 1.0];
}

function createMetricRing(value) {
    let numericValue = Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : null;
    const wrap = new St.Widget({
        style_class: 'ai-metric-ring-wrap',
        layout_manager: new Clutter.BinLayout(),
    });
    wrap.set_size(94, 94);

    const drawing = new St.DrawingArea({style_class: 'ai-metric-ring'});
    drawing.set_size(94, 94);
    drawing.connect('repaint', area => {
        const [width, height] = area.get_surface_size();
        if (!width || !height)
            return;
        const context = area.get_context();
        const centerX = width / 2;
        const centerY = height / 2;
        const radius = Math.min(width, height) / 2 - 9;
        const start = -Math.PI / 2;
        const end = start + (Math.PI * 2 * (numericValue ?? 0) / 100);

        context.setLineWidth(8);
        context.setLineCap(1);
        context.setSourceRGBA(0.17, 0.17, 0.17, 0.95);
        context.arc(centerX, centerY, radius, 0, Math.PI * 2);
        context.stroke();

        if (numericValue !== null) {
            context.setSourceRGBA(...cpuColor(numericValue));
            context.arc(centerX, centerY, radius, start, end);
            context.stroke();
        }
        context.$dispose();
    });
    wrap.add_child(drawing);

    const valueLabel = sidebarLabel(
        numericValue === null ? '—' : `${numericValue}%`,
        'ai-ring-value', {
        x_align: Clutter.ActorAlign.CENTER,
        y_align: Clutter.ActorAlign.CENTER,
    });
    wrap.add_child(valueLabel);
    wrap.setMetric = nextValue => {
        numericValue = Number.isFinite(nextValue) ? Math.max(0, Math.min(100, nextValue)) : null;
        valueLabel.set_text(numericValue === null ? '—' : `${numericValue}%`);
        drawing.queue_repaint();
    };
    return wrap;
}

const SidebarView = GObject.registerClass(
class SidebarView extends St.Widget {
    _init(runtime) {
        super._init({
            style_class: 'ai-sidebar-view',
            layout_manager: new Clutter.BinLayout(),
            x_expand: true,
            y_expand: true,
        });
        this._runtime = runtime;
        this._refreshing = false;
        this._securityRefreshing = false;
        this._securityJobId = null;
        this._securityJobPollSourceId = 0;
        this._securityJobDiscoverySourceId = 0;
        this._securityQuarantineReceipt = null;
        this._section = 'system';
        this._disposed = false;
        this.connect('destroy', () => {
            this._disposed = true;
            if (this._refreshSourceId) {
                GLib.Source.remove(this._refreshSourceId);
                this._refreshSourceId = 0;
            }
            this._stopProcessOverlayRefresh();
            if (this._securityJobPollSourceId) {
                GLib.Source.remove(this._securityJobPollSourceId);
                this._securityJobPollSourceId = 0;
            }
            if (this._securityJobDiscoverySourceId) {
                GLib.Source.remove(this._securityJobDiscoverySourceId);
                this._securityJobDiscoverySourceId = 0;
            }
        });
        this._refreshSourceId = GLib.timeout_add_seconds(
            GLib.PRIORITY_DEFAULT,
            3,
            () => {
                if (this._disposed)
                    return GLib.SOURCE_REMOVE;
                if (this.visible)
                    this.refresh();
                return GLib.SOURCE_CONTINUE;
            },
        );
        this._body = new St.BoxLayout({
            vertical: true,
            x_expand: true,
            y_expand: true,
        });
        this.add_child(this._body);
        this._body.add_child(this._buildSectionSwitcher());
        this._scroll = new St.ScrollView({
            style_class: 'ai-sidebar-scroll',
            x_expand: true,
            y_expand: true,
        });
        this._scroll.set_policy(St.PolicyType.NEVER, St.PolicyType.AUTOMATIC);

        this._sections = new St.BoxLayout({
            vertical: true,
            x_expand: true,
        });
        this._content = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-sidebar-content',
            x_expand: true,
        });
        this._securityContent = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-sidebar-content',
            x_expand: true,
        });
        this._securityContent.hide();
        this._sections.add_child(this._content);
        this._sections.add_child(this._securityContent);
        this._scroll.set_child(this._sections);
        this._body.add_child(this._scroll);

        this._content.add_child(this._buildStatusCard());
        this._content.add_child(this._buildTaskCard());
        this._content.add_child(this._buildActionsCard());
        this._buildSecurityContent();
        this._securityJobDiscoverySourceId = GLib.timeout_add_seconds(
            GLib.PRIORITY_DEFAULT,
            2,
            () => {
                if (this._disposed)
                    return GLib.SOURCE_REMOVE;
                this._discoverSecurityJob();
                return GLib.SOURCE_CONTINUE;
            },
        );
        this._historyCard = this._buildHistoryCard();
        this._historyCard.hide();
        this._historyButton = this._buildHistoryButton();
        this._body.add_child(this._historyButton);
        this._overlay = this._buildOverlay();
        this.add_child(this._overlay);
        this._processes = [];
        this._showAllProcesses = false;
        this._processSort = 'cpu';
        this._processOrder = 'desc';
    }

    _buildSectionSwitcher() {
        const switcher = new St.BoxLayout({
            style_class: 'ai-sidebar-sections',
            x_expand: true,
        });
        this._securitySectionButton = new St.Button({
            label: 'Security Center',
            style_class: 'ai-sidebar-section',
            x_expand: true,
        });
        this._systemSectionButton = new St.Button({
            label: t('Система и задачи'),
            style_class: 'ai-sidebar-section active',
            x_expand: true,
        });
        this._securitySectionButton.connect(
            'clicked', () => this._selectSection('security'),
        );
        this._systemSectionButton.connect(
            'clicked', () => this._selectSection('system'),
        );
        switcher.add_child(this._securitySectionButton);
        switcher.add_child(this._systemSectionButton);
        return switcher;
    }

    _selectSection(section) {
        if (!['system', 'security'].includes(section))
            return;
        this._section = section;
        const security = section === 'security';
        this._content.visible = !security;
        this._securityContent.visible = security;
        this._historyButton.visible = !security;
        if (security) {
            this._securitySectionButton.add_style_class_name('active');
            this._systemSectionButton.remove_style_class_name('active');
        } else {
            this._securitySectionButton.remove_style_class_name('active');
            this._systemSectionButton.add_style_class_name('active');
        }
        this._scroll.get_vadjustment().value = 0;
        this.refresh();
    }

    _buildSecurityContent() {
        const summary = this._card('Security Center');
        this._securityState = this._boundMetricRow(summary, t('Состояние'), t('проверка…'));
        this._securityVersion = this._boundMetricRow(summary, t('Версия'), '—');
        summary.add_child(sidebarLabel(
            t('Локальная проверка. Данные не отправляются наружу.'),
            'ai-sidebar-caption',
        ));
        this._securityContent.add_child(summary);

        const scan = this._card(t('Запуск проверки'));
        const profiles = new St.BoxLayout({style_class: 'ai-security-actions', x_expand: true});
        this._securityQuickButton = new St.Button({
            label: t('Быстрая'),
            style_class: 'ai-sidebar-action',
            x_expand: true,
        });
        this._securityFullButton = new St.Button({
            label: t('Полная'),
            style_class: 'ai-sidebar-action',
            x_expand: true,
        });
        this._securityQuickButton.connect(
            'clicked', () => this._runSecurityScan({target: 'quick'}),
        );
        this._securityFullButton.connect(
            'clicked', () => this._runSecurityScan({target: 'full'}),
        );
        profiles.add_child(this._securityQuickButton);
        profiles.add_child(this._securityFullButton);
        scan.add_child(profiles);
        this._securitySelection = sidebarLabel(
            t('Выберите файл или папку в системном проводнике.'),
            'ai-sidebar-caption',
            {wrap: true},
        );
        scan.add_child(this._securitySelection);
        const targetActions = new St.BoxLayout({
            style_class: 'ai-security-actions',
            x_expand: true,
        });
        this._securityFileButton = new St.Button({
            label: t('Выбрать файл'),
            style_class: 'ai-sidebar-action',
            x_expand: true,
        });
        this._securityFolderButton = new St.Button({
            label: t('Выбрать папку'),
            style_class: 'ai-sidebar-action',
            x_expand: true,
        });
        this._securityFileButton.connect(
            'clicked', () => this._chooseSecurityTarget('file'),
        );
        this._securityFolderButton.connect(
            'clicked', () => this._chooseSecurityTarget('folder'),
        );
        targetActions.add_child(this._securityFileButton);
        targetActions.add_child(this._securityFolderButton);
        scan.add_child(targetActions);
        this._securityScanResult = sidebarLabel(
            t('Быстрая проверка охватывает типичные рискованные места. Полная — все разрешённые области.'),
            'ai-sidebar-caption',
            {wrap: true},
        );
        scan.add_child(this._securityScanResult);
        this._securityCancelButton = new St.Button({
            label: t('Отменить проверку'),
            style_class: 'ai-sidebar-action ai-sidebar-action-wide',
        });
        this._securityCancelButton.hide();
        this._securityCancelButton.connect('clicked', () => this._cancelSecurityJob());
        scan.add_child(this._securityCancelButton);
        this._securityContent.add_child(scan);

        const automation = this._card(t('Фоновая защита'));
        this._securityAutomaticButton = new St.Button({
            label: t('Автоматические проверки: выкл'),
            style_class: 'ai-sidebar-action ai-sidebar-action-wide',
            toggle_mode: true,
        });
        this._securityAutomaticButton.connect(
            'clicked', () => this._setAutomaticSecurityScans(
                this._securityAutomaticButton.checked,
            ),
        );
        automation.add_child(this._securityAutomaticButton);
        this._securityAutomaticDetail = sidebarLabel(
            t('Ручные проверки всегда доступны. Автоматический quick scan выключен.'),
            'ai-sidebar-caption',
            {wrap: true},
        );
        automation.add_child(this._securityAutomaticDetail);
        this._securityHistory = sidebarLabel(
            t('История проверок пока пуста.'),
            'ai-sidebar-caption',
            {wrap: true},
        );
        automation.add_child(this._securityHistory);
        this._securityContent.add_child(automation);

        const checks = this._card(t('Проверки Ubuntu'));
        this._securityChecks = new St.BoxLayout({vertical: true, x_expand: true});
        checks.add_child(this._securityChecks);
        this._securityContent.add_child(checks);

        const findings = this._card(t('Активные находки'));
        this._securityFindings = new St.BoxLayout({vertical: true, x_expand: true});
        findings.add_child(this._securityFindings);
        this._securityContent.add_child(findings);

        this._securityConfirmation = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-sidebar-card',
            x_expand: true,
        });
        this._securityConfirmation.hide();
        this._securityContent.add_child(this._securityConfirmation);

        const quarantine = this._card(t('Карантин'));
        this._securityQuarantine = new St.BoxLayout({vertical: true, x_expand: true});
        quarantine.add_child(this._securityQuarantine);
        this._securityContent.add_child(quarantine);

        const refresh = new St.Button({
            label: t('Обновить Security Center'),
            style_class: 'ai-sidebar-action ai-sidebar-action-wide',
            x_expand: true,
        });
        refresh.connect('clicked', () => this._refreshSecurity());
        this._securityContent.add_child(refresh);
    }

    async _chooseSecurityTarget(target) {
        if (this._securityScanInFlight)
            return;
        try {
            const uri = await chooseLocalSecurityTarget(target === 'folder');
            if (!uri || this._disposed)
                return;
            const relativePath = homeRelativePathFromUri(uri);
            this._securitySelection.set_text(t`Выбрано: ${relativePath}`);
            const payload = {target, relative_path: relativePath};
            if (target === 'folder')
                payload.mode = 'full';
            this._runSecurityScan(payload);
        } catch (_error) {
            if (!this._disposed) {
                this._securityScanResult.set_text(
                    t('Можно выбрать только локальный объект внутри домашней папки.'),
                );
            }
        }
    }

    async _runSecurityScan(payload) {
        if (this._securityScanInFlight)
            return;
        this._securityScanInFlight = true;
        this._setSecurityScanBusy(true);
        this._securityScanResult.set_text(t('Проверка ставится в очередь…'));
        try {
            const job = await this._runtime.securityJobStart(payload);
            if (this._disposed)
                return;
            this._securityJobId = job.job_id;
            this._securityCancelButton.show();
            this._renderSecurityJob(job);
            this._startSecurityJobPolling();
        } catch (_error) {
            if (!this._disposed) {
                this._securityScanResult.set_text(t('Не удалось выполнить проверку.'));
                const scanTitle = SECURITY_SCAN_TITLES[payload.target] ?? t('Проверка');
                notifyUser(scanTitle, t('Не удалось выполнить проверку.'));
                this._securityScanInFlight = false;
                this._setSecurityScanBusy(false);
            }
        }
    }

    _setSecurityScanBusy(busy) {
        [
            this._securityQuickButton,
            this._securityFullButton,
            this._securityFileButton,
            this._securityFolderButton,
        ].forEach(button => button.reactive = !busy);
    }

    _startSecurityJobPolling() {
        if (this._securityJobPollSourceId)
            return;
        this._securityJobPollSourceId = GLib.timeout_add_seconds(
            GLib.PRIORITY_DEFAULT,
            1,
            () => {
                this._pollSecurityJob();
                return this._disposed || !this._securityJobId
                    ? GLib.SOURCE_REMOVE
                    : GLib.SOURCE_CONTINUE;
            },
        );
        this._pollSecurityJob();
    }

    async _discoverSecurityJob() {
        if (this._securityJobId || this._securityJobDiscoveryInFlight)
            return;
        this._securityJobDiscoveryInFlight = true;
        try {
            const job = await this._runtime.securityJobStatus();
            if (this._disposed || !job?.job_id || this._securityJobId)
                return;
            this._securityJobId = job.job_id;
            this._securityScanInFlight = true;
            this._securityCancelButton.show();
            this._setSecurityScanBusy(true);
            this._renderSecurityJob(job);
            this._startSecurityJobPolling();
        } catch (_error) {
            // Discovery is best-effort; the Security Center view reports hard failures.
        } finally {
            this._securityJobDiscoveryInFlight = false;
        }
    }

    _stopSecurityJobTracking() {
        if (this._securityJobPollSourceId)
            GLib.Source.remove(this._securityJobPollSourceId);
        this._securityJobPollSourceId = 0;
        this._securityJobId = null;
        this._securityScanInFlight = false;
        this._securityCancelButton.hide();
        this._setSecurityScanBusy(false);
    }

    async _pollSecurityJob() {
        const jobId = this._securityJobId;
        if (!jobId || this._securityJobPollInFlight)
            return;
        this._securityJobPollInFlight = true;
        try {
            const job = await this._runtime.securityJobStatus(jobId);
            if (this._disposed || this._securityJobId !== jobId)
                return;
            this._renderSecurityJob(job);
            const view = securityJobPresentation(job);
            if (view.final) {
                const scanTitle = SECURITY_SCAN_TITLES[job.target] ?? t('Проверка');
                notifyUser(t`${scanTitle} завершена`, `${view.title}. ${view.detail}`);
                this._stopSecurityJobTracking();
                await this._refreshSecurity();
            }
        } catch (_error) {
            if (this._disposed || this._securityJobId !== jobId)
                return;
            this._securityScanResult.set_text(t('Нет связи с проверкой. Повторяю подключение…'));
            try {
                const active = await this._runtime.securityJobStatus();
                if (this._disposed || this._securityJobId !== jobId)
                    return;
                if (active?.job_id) {
                    this._securityJobId = active.job_id;
                    this._renderSecurityJob(active);
                } else if (active?.job === null) {
                    this._stopSecurityJobTracking();
                    this._securityScanResult.set_text(t('Активных проверок нет. Последние результаты доступны в истории.'));
                    await this._refreshSecurity();
                }
            } catch (_discoveryError) {
                // Keep the job reserved while its actual state is unknown.
            }
        } finally {
            this._securityJobPollInFlight = false;
        }
    }

    _renderSecurityJob(job) {
        const view = securityJobPresentation(job);
        this._securityScanResult.set_text(`${view.title}. ${view.detail}`);
    }

    async _cancelSecurityJob() {
        if (!this._securityJobId)
            return;
        this._securityCancelButton.reactive = false;
        try {
            const job = await this._runtime.securityJobCancel(this._securityJobId);
            if (!this._disposed)
                this._renderSecurityJob(job);
        } catch (_error) {
            if (!this._disposed)
                this._securityScanResult.set_text(t('Не удалось отменить проверку.'));
        } finally {
            if (!this._disposed)
                this._securityCancelButton.reactive = true;
        }
    }

    async _setAutomaticSecurityScans(enabled) {
        this._securityAutomaticButton.reactive = false;
        try {
            const settings = await this._runtime.securityJobSettings(enabled);
            if (!this._disposed)
                this._renderSecuritySettings(settings);
        } catch (_error) {
            if (!this._disposed) {
                this._securityAutomaticButton.checked = !enabled;
                this._securityAutomaticDetail.set_text(t('Не удалось сохранить настройку.'));
            }
        } finally {
            if (!this._disposed)
                this._securityAutomaticButton.reactive = true;
        }
    }

    _renderSecuritySettings(settings) {
        const enabled = settings?.automatic_scans_enabled === true;
        this._securityAutomaticButton.checked = enabled;
        this._securityAutomaticButton.label = t`Автоматические проверки: ${enabled ? t('вкл') : t('выкл')}`;
        this._securityAutomaticDetail.set_text(
            enabled
                ? t('Quick scan запускается автоматически раз в 24 часа.')
                : t('Ручные проверки всегда доступны. Автоматический quick scan выключен.'),
        );
    }

    _renderSecurityHistory(history) {
        const jobs = Array.isArray(history?.jobs) ? history.jobs.slice(0, 3) : [];
        if (!jobs.length) {
            this._securityHistory.set_text(t('История проверок пока пуста.'));
            return;
        }
        const lines = jobs.map(job => {
            const label = SECURITY_SCAN_TITLES[job.target] ?? t('Проверка');
            const view = securityJobPresentation(job);
            return t`${label}: ${view.title.toLowerCase()} · файлов ${job.scanned_files ?? 0}`;
        });
        this._securityHistory.set_text(t`Последние проверки:\n${lines.join('\n')}`);
    }

    _securityItem(item) {
        const row = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-security-item',
            x_expand: true,
        });
        row.add_child(metricRow(item.title, item.status));
        row.add_child(sidebarLabel(item.detail, 'ai-sidebar-caption', {wrap: true}));
        return row;
    }

    _securityFindingItem(item) {
        const row = this._securityItem(item);
        const action = new St.Button({
            label: t('Поместить в карантин'),
            style_class: 'ai-sidebar-action',
            x_align: Clutter.ActorAlign.START,
            reactive: Number.isInteger(item.findingId),
        });
        action.connect('clicked', () => this._prepareSecurityQuarantine(item, action));
        row.add_child(action);
        return row;
    }

    _securityQuarantineItem(item) {
        const row = this._securityItem(item);
        if (item.canRestore === false)
            return row;
        const action = new St.Button({
            label: t('Восстановить'),
            style_class: 'ai-sidebar-action',
            x_align: Clutter.ActorAlign.START,
            reactive: Boolean(item.quarantineId),
        });
        action.connect('clicked', () => this._confirmSecurityRestore(item));
        row.add_child(action);
        return row;
    }

    async _prepareSecurityQuarantine(item, button) {
        if (this._securityQuarantineInFlight || this._securityQuarantineReceipt)
            return;
        this._securityQuarantineInFlight = true;
        button.reactive = false;
        try {
            const receipt = await this._runtime.securityQuarantinePrepare(item.findingId);
            if (this._disposed)
                return;
            this._securityQuarantineReceipt = receipt;
            this._showSecurityConfirmation({
                title: t('Поместить файл в карантин?'),
                details: [
                    t`Файл: ${item.relativePath}`,
                    t`Размер: ${formatBytes(item.sizeBytes)}`,
                    t('Файл будет перемещён в закрытое хранилище. Его можно восстановить.'),
                ],
                confirmLabel: t('Поместить в карантин'),
                onCancel: async () => {
                    try {
                        await this._runtime.securityQuarantineCancel(receipt.quarantine_id);
                    } catch (_error) {
                        // Uncommitted receipts are invalidated when the worker restarts.
                    }
                    this._securityQuarantineReceipt = null;
                    this._hideSecurityConfirmation();
                },
                onConfirm: () => this._commitSecurityQuarantine(receipt),
            });
        } catch (_error) {
            if (!this._disposed)
                this._securityScanResult.set_text(t('Не удалось подготовить карантин. Файл не изменён.'));
        } finally {
            this._securityQuarantineInFlight = false;
            if (!this._disposed)
                button.reactive = !this._securityQuarantineReceipt;
        }
    }

    _confirmSecurityRestore(item) {
        if (this._securityConfirmation.visible)
            return;
        this._showSecurityConfirmation({
            title: t('Восстановить файл из карантина?'),
            details: [
                t`Исходное место: ${item.relativePath}`,
                t`Размер: ${formatBytes(item.sizeBytes)}`,
                t('Существующий файл не будет перезаписан.'),
            ],
            confirmLabel: t('Восстановить'),
            onCancel: () => this._hideSecurityConfirmation(),
            onConfirm: () => this._restoreSecurityQuarantine(item),
        });
    }

    _showSecurityConfirmation({title, details, confirmLabel, onCancel, onConfirm}) {
        this._securityConfirmation.destroy_all_children();
        this._securityConfirmation.add_child(sidebarLabel(title, 'ai-sidebar-title'));
        for (const detail of details) {
            this._securityConfirmation.add_child(sidebarLabel(
                detail, 'ai-sidebar-caption', {wrap: true},
            ));
        }
        const actions = new St.BoxLayout({style_class: 'ai-security-actions', x_expand: true});
        const cancel = new St.Button({
            label: t('Отмена'),
            style_class: 'ai-sidebar-action',
            x_expand: true,
        });
        const confirm = new St.Button({
            label: confirmLabel,
            style_class: 'ai-sidebar-action',
            x_expand: true,
        });
        cancel.connect('clicked', async () => {
            cancel.reactive = false;
            confirm.reactive = false;
            await onCancel();
        });
        confirm.connect('clicked', async () => {
            cancel.reactive = false;
            confirm.reactive = false;
            await onConfirm();
        });
        actions.add_child(cancel);
        actions.add_child(confirm);
        this._securityConfirmation.add_child(actions);
        this._securityConfirmation.show();
    }

    _hideSecurityConfirmation() {
        this._securityConfirmation.hide();
        this._securityConfirmation.destroy_all_children();
    }

    async _commitSecurityQuarantine(receipt) {
        try {
            const result = await this._runtime.securityQuarantineCommit(
                receipt.quarantine_id,
            );
            if (result.state !== 'quarantined')
                throw new Error('quarantine_failed');
            notifyUser('Security Center', t('Угроза помещена в карантин.'));
            this._hideSecurityConfirmation();
            await this._refreshSecurity();
        } catch (_error) {
            if (!this._disposed)
                this._securityScanResult.set_text(t('Не удалось поместить файл в карантин.'));
            this._hideSecurityConfirmation();
        } finally {
            this._securityQuarantineReceipt = null;
        }
    }

    async _restoreSecurityQuarantine(item) {
        try {
            const result = await this._runtime.securityQuarantineRestore(
                item.quarantineId,
            );
            if (result.state !== 'restored')
                throw new Error('restore_failed');
            notifyUser('Security Center', t('Файл восстановлен из карантина.'));
            this._hideSecurityConfirmation();
            await this._refreshSecurity();
        } catch (_error) {
            if (!this._disposed)
                this._securityScanResult.set_text(
                    t('Не удалось восстановить файл. Возможно, исходное место уже занято.'),
                );
            this._hideSecurityConfirmation();
        }
    }

    _card(title) {
        const card = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-sidebar-card',
            x_expand: true,
        });
        card.add_child(sidebarLabel(title, 'ai-sidebar-title'));
        return card;
    }

    _buildStatusCard() {
        const card = this._card(t('Состояние системы'));
        this._runtimeState = this._boundMetricRow(card, t('Ядро'), t('проверка…'));
        this._capabilityState = this._boundMetricRow(card, t('Возможности'), '—');
        this._indexState = this._boundMetricRow(card, t('Индекс'), '—');
        this._schedulerState = this._boundMetricRow(card, t('Фоновая обработка'), '—');
        card.add_child(sidebarLabel(t('Системный монитор'), 'ai-sidebar-kicker'));
        this._monitorSummary = sidebarLabel(t('подключение…'), 'ai-sidebar-caption');
        card.add_child(this._monitorSummary);
        const metrics = new St.BoxLayout({style_class: 'ai-status-main', x_expand: true});
        this._cpuMetric = metricBlock(t('Загрузка ЦП'), null, t('модуль не подключён'));
        this._memoryMetric = metricBlock(t('Оперативная память'), null, t('модуль не подключён'));
        this._batteryMetric = metricBlock(t('Батарея'), null, t('модуль не подключён'), 'ai-battery-metric');
        metrics.add_child(this._cpuMetric);
        metrics.add_child(this._memoryMetric);
        metrics.add_child(this._batteryMetric);
        card.add_child(metrics);
        card.add_child(sidebarLabel(t('Свободное место на дисках'), 'ai-sidebar-kicker'));
        this._diskList = new St.BoxLayout({vertical: true, x_expand: true});
        card.add_child(this._diskList);
        return card;
    }

    _boundMetricRow(card, label, initial) {
        const row = new St.BoxLayout({style_class: 'ai-sidebar-metric-row', x_expand: true});
        row.add_child(sidebarLabel(label, 'ai-sidebar-metric-label', {x_expand: true}));
        const value = sidebarLabel(initial, 'ai-sidebar-metric-value');
        row.add_child(value);
        card.add_child(row);
        return value;
    }

    _buildTaskCard() {
        const card = this._card(t('Мини-диспетчер задач'));
        const header = new St.BoxLayout({style_class: 'ai-process-header', x_expand: true});
        header.add_child(sidebarLabel(t('Приложение'), 'ai-process-heading', {x_expand: true}));
        header.add_child(sidebarLabel(t('ЦП'), 'ai-process-heading ai-process-heading-cpu'));
        header.add_child(sidebarLabel(t('Память'), 'ai-process-heading ai-process-heading-memory'));
        card.add_child(header);
        this._processList = new St.BoxLayout({vertical: true, x_expand: true});
        card.add_child(this._processList);
        this._processCaption = sidebarLabel(
            t('Данные появятся после подключения модуля системного мониторинга.'),
            'ai-sidebar-caption',
        );
        card.add_child(this._processCaption);
        this._processButton = new St.Button({
            label: t('Показать все процессы'),
            style_class: 'ai-sidebar-action',
            x_align: Clutter.ActorAlign.START,
            reactive: true,
        });
        this._processButton.connect('clicked', () => {
            this._openProcessesOverlay();
        });
        card.add_child(this._processButton);
        return card;
    }

    _buildActionsCard() {
        const card = this._card(t('Быстрые системные действия'));
        const refreshButton = new St.Button({
            label: t('Обновить системные данные'),
            style_class: 'ai-sidebar-action ai-sidebar-action-wide',
            x_expand: true,
        });
        refreshButton.connect('clicked', () => this.refresh());
        card.add_child(refreshButton);

        const settingsButton = new St.Button({
            label: t('Открыть настройки'),
            style_class: 'ai-sidebar-action ai-sidebar-action-wide',
            x_expand: true,
        });
        settingsButton.connect('clicked', () => {
            if (!launchSystemApp(['gnome-control-center']))
                notifyUser(t('Настройки Ubuntu'), t('Системные настройки недоступны.'));
        });
        card.add_child(settingsButton);

        const updatesButton = new St.Button({
            label: t('Проверить обновления Ubuntu'),
            style_class: 'ai-sidebar-action ai-sidebar-action-wide',
            x_expand: true,
        });
        updatesButton.connect('clicked', () => this._checkUbuntuUpdates(updatesButton));
        card.add_child(updatesButton);
        return card;
    }

    async _checkUbuntuUpdates(button) {
        if (button._checking)
            return;
        button._checking = true;
        button.label = t('Проверяю обновления…');
        button.reactive = false;
        try {
            const result = await this._runtime.checkSystemUpdates();
            const presentation = systemUpdatePresentation(result);
            notifyUser(t('Обновления Ubuntu'), presentation.message);
            if (!presentation.openManager)
                return;
            if (!launchUpdateManager())
                notifyUser(t('Обновления Ubuntu'), t('Менеджер обновлений недоступен.'));
        } catch (error) {
            notifyUser(
                t('Обновления Ubuntu'),
                t('Ядро не смогло проверить обновления. Открываю менеджер обновлений.'),
            );
            if (!launchUpdateManager())
                notifyUser(t('Обновления Ubuntu'), t('Менеджер обновлений недоступен.'));
            logError(error, 'AI-native Linux: backend update check failed');
        } finally {
            button._checking = false;
            button.reactive = true;
            button.label = t('Проверить обновления Ubuntu');
        }
    }

    _buildHistoryCard() {
        const card = this._card(t('Последние действия'));
        this._taskList = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-task-list',
            x_expand: true,
        });
        card.add_child(this._taskList);
        return card;
    }

    _buildHistoryButton() {
        const button = new St.Button({
            label: t('Последние действия'),
            style_class: 'ai-sidebar-history',
            x_expand: true,
        });
        button.connect('clicked', () => {
            this._openHistoryOverlay();
        });
        return button;
    }

    openTaskLedger(taskId) {
        const hasTask = typeof taskId === 'string' && taskId.length > 0;
        this._openHistoryOverlay(!hasTask);
        if (hasTask)
            this._showTaskDetail(taskId);
    }

    _buildOverlay() {
        const overlay = new St.Widget({
            style_class: 'ai-sidebar-overlay',
            layout_manager: new Clutter.BinLayout(),
            x_expand: true,
            y_expand: true,
        });
        const panel = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-sidebar-overlay-panel',
            x_expand: true,
            y_expand: true,
        });
        const header = new St.BoxLayout({style_class: 'ai-sidebar-overlay-header', x_expand: true});
        this._overlayTitle = sidebarLabel(t('Последние действия'), 'ai-sidebar-title', {x_expand: true});
        header.add_child(this._overlayTitle);
        const close = new St.Button({label: '×', style_class: 'ai-sidebar-overlay-close'});
        close.connect('clicked', () => this._closeOverlay());
        header.add_child(close);
        panel.add_child(header);
        this._overlayScroll = new St.ScrollView({
            style_class: 'ai-sidebar-overlay-scroll',
            x_expand: true,
            y_expand: true,
        });
        this._overlayScroll.set_policy(St.PolicyType.NEVER, St.PolicyType.AUTOMATIC);
        this._overlayContent = new St.BoxLayout({
            vertical: true,
            style_class: 'ai-sidebar-overlay-content',
            x_expand: true,
        });
        this._overlayScroll.set_child(this._overlayContent);
        panel.add_child(this._overlayScroll);
        overlay.add_child(panel);
        overlay.hide();
        return overlay;
    }

    _closeOverlay() {
        this._stopProcessOverlayRefresh();
        this._overlayMode = null;
        this._overlayProcessList = null;
        this._overlay.hide();
        this._historyCard.hide();
    }

    _prepareOverlay(title) {
        this._stopProcessOverlayRefresh();
        this._overlayMode = null;
        this._overlayProcessList = null;
        this._overlayTitle.set_text(title);
        this._overlayContent.destroy_all_children();
        this._overlay.show();
    }

    _openHistoryOverlay(loadTasks = true) {
        this._prepareOverlay(t('Последние действия'));
        this._taskList = new St.BoxLayout({vertical: true, style_class: 'ai-task-list', x_expand: true});
        this._overlayContent.add_child(this._taskList);
        if (loadTasks)
            this.refreshTasks();
    }

    _openProcessesOverlay() {
        this._prepareOverlay(t('Все процессы'));
        this._overlayMode = 'processes';
        const toolbar = new St.BoxLayout({style_class: 'ai-process-overlay-toolbar', x_expand: true});
        toolbar.add_child(sidebarLabel(t('Сортировать:'), 'ai-sidebar-caption', {x_expand: true}));
        const cpu = new St.Button({label: t('ЦП'), style_class: 'ai-process-sort'});
        const memory = new St.Button({label: t('Память'), style_class: 'ai-process-sort'});
        cpu.connect('clicked', () => this._sortProcesses('cpu'));
        memory.connect('clicked', () => this._sortProcesses('memory'));
        toolbar.add_child(cpu);
        toolbar.add_child(memory);
        this._overlayContent.add_child(toolbar);
        const header = new St.BoxLayout({style_class: 'ai-process-header', x_expand: true});
        header.add_child(sidebarLabel(t('Приложение'), 'ai-process-heading', {x_expand: true}));
        header.add_child(sidebarLabel(t('ЦП'), 'ai-process-heading ai-process-heading-cpu'));
        header.add_child(sidebarLabel(t('Память'), 'ai-process-heading ai-process-heading-memory'));
        this._overlayContent.add_child(header);
        this._overlayProcessList = new St.BoxLayout({vertical: true, x_expand: true});
        this._overlayContent.add_child(this._overlayProcessList);
        this._renderOverlayProcesses(this._processes);
        this._sortProcesses(this._processSort, true);
        this._startProcessOverlayRefresh();
    }

    _startProcessOverlayRefresh() {
        this._stopProcessOverlayRefresh();
        this._processOverlayRefreshSourceId = GLib.timeout_add_seconds(
            GLib.PRIORITY_DEFAULT,
            3,
            () => {
                if (this._disposed || !this._overlay.visible || this._overlayMode !== 'processes') {
                    this._processOverlayRefreshSourceId = 0;
                    return GLib.SOURCE_REMOVE;
                }
                this._sortProcesses(this._processSort, true);
                return GLib.SOURCE_CONTINUE;
            },
        );
    }

    _stopProcessOverlayRefresh() {
        if (this._processOverlayRefreshSourceId) {
            GLib.Source.remove(this._processOverlayRefreshSourceId);
            this._processOverlayRefreshSourceId = 0;
        }
    }

    async _sortProcesses(sort, initial = false) {
        if (!initial && sort === this._processSort)
            this._processOrder = this._processOrder === 'desc' ? 'asc' : 'desc';
        else if (sort !== this._processSort)
            this._processOrder = 'desc';
        this._processSort = sort;
        try {
            const response = await this._runtime.systemStatus({
                process_limit: 50,
                process_sort: this._processSort,
                process_order: this._processOrder,
            });
            if (!this._disposed)
                this._renderOverlayProcesses(monitorPresentation(response).processes);
        } catch (_error) {
            if (!this._disposed)
                this._renderOverlayProcesses(this._processes);
        }
    }

    _renderOverlayProcesses(processes) {
        if (this._overlayMode !== 'processes' || !this._overlayProcessList)
            return;
        this._overlayProcessList.destroy_all_children();
        if (!processes.length) {
            this._overlayProcessList.add_child(sidebarLabel(t('Процессы недоступны.'), 'ai-sidebar-caption'));
            return;
        }
        for (const process of processes)
            this._overlayProcessList.add_child(processRow(`${process.name} (${process.pid})`, process.cpu, process.memory));
    }

    refresh() {
        return this._section === 'security'
            ? this._refreshSecurity()
            : this._refreshSystem();
    }

    async _refreshSystem() {
        if (this._refreshing)
            return;
        this._refreshing = true;
        try {
            const [coreResult, monitorResult] = await Promise.allSettled([
                Promise.all([
                this._runtime.health(),
                this._runtime.capabilities(),
                this._runtime.indexStatus(),
                this._runtime.tasks(),
                ]),
                this._runtime.systemStatus(),
            ]);
            if (this._disposed)
                return;
            if (coreResult.status === 'fulfilled') {
                const [health, capabilities, index, tasks] = coreResult.value;
                const status = systemPresentation(health, capabilities, index);
                this._runtimeState.set_text(status.runtime);
                this._capabilityState.set_text(status.capabilities);
                this._indexState.set_text(status.index);
                this._schedulerState.set_text(status.scheduler);
                this._renderTasks(tasks.tasks ?? []);
            } else {
                this._runtimeState.set_text(t('недоступно'));
                this._capabilityState.set_text('—');
                this._indexState.set_text('—');
                this._schedulerState.set_text('—');
                this._renderTasks([]);
            }
            this._renderMonitor(monitorResult.status === 'fulfilled' ? monitorResult.value : null);
        } finally {
            this._refreshing = false;
        }
    }

    async _refreshSecurity() {
        if (this._securityRefreshing)
            return;
        this._securityRefreshing = true;
        try {
            const [snapshot, settings, history, active] = await Promise.all([
                this._runtime.securitySnapshot(),
                this._runtime.securityJobSettings(),
                this._runtime.securityJobHistory(5),
                this._runtime.securityJobStatus(),
            ]);
            if (this._disposed)
                return;
            const view = securityPresentation(snapshot);
            this._renderSecuritySettings(settings);
            this._renderSecurityHistory(history);
            if (active?.job === null && this._securityJobId)
                this._stopSecurityJobTracking();
            if (active?.job_id && !this._securityJobId) {
                this._securityJobId = active.job_id;
                this._securityScanInFlight = true;
                this._securityCancelButton.show();
                this._setSecurityScanBusy(true);
                this._renderSecurityJob(active);
                this._startSecurityJobPolling();
            }
            this._securityState.set_text(view.summary.label);
            this._securityVersion.set_text(view.moduleVersion);
            this._securityChecks.destroy_all_children();
            this._securityFindings.destroy_all_children();
            this._securityQuarantine.destroy_all_children();
            if (view.checks.length === 0) {
                this._securityChecks.add_child(sidebarLabel(
                    t('Проверки недоступны.'), 'ai-sidebar-caption',
                ));
            } else {
                for (const item of view.checks)
                    this._securityChecks.add_child(this._securityItem(item));
            }
            if (view.findings.length === 0) {
                this._securityFindings.add_child(sidebarLabel(
                    t('Активных находок нет.'), 'ai-sidebar-caption',
                ));
            } else {
                for (const item of view.findings)
                    this._securityFindings.add_child(this._securityFindingItem(item));
            }
            if (view.quarantine.length === 0) {
                this._securityQuarantine.add_child(sidebarLabel(
                    t('Карантин пуст.'), 'ai-sidebar-caption',
                ));
            } else {
                for (const item of view.quarantine)
                    this._securityQuarantine.add_child(this._securityQuarantineItem(item));
            }
        } catch (_error) {
            if (this._disposed)
                return;
            this._securityState.set_text(t('недоступен'));
            this._securityVersion.set_text('—');
            this._securityChecks.destroy_all_children();
            this._securityFindings.destroy_all_children();
            this._securityQuarantine.destroy_all_children();
            this._securityChecks.add_child(sidebarLabel(
                t('Модуль защиты сейчас недоступен.'), 'ai-sidebar-caption',
            ));
            this._securityFindings.add_child(sidebarLabel(
                t('Данные о находках недоступны.'), 'ai-sidebar-caption',
            ));
            this._securityQuarantine.add_child(sidebarLabel(
                t('Данные карантина недоступны.'), 'ai-sidebar-caption',
            ));
        } finally {
            this._securityRefreshing = false;
        }
    }

    _renderMonitor(snapshot) {
        const view = monitorPresentation(snapshot);
        this._monitorSummary.set_text(view.summary);
        this._cpuMetric.setMetric(view.cpu.value, view.cpu.detail);
        this._memoryMetric.setMetric(view.memory.value, view.memory.detail);
        this._batteryMetric.setMetric(view.battery.value, view.battery.detail);
        this._diskList.destroy_all_children();
        if (!view.disks.length) {
            this._diskList.add_child(sidebarLabel(t('Диски недоступны.'), 'ai-sidebar-caption'));
        } else {
            for (const disk of view.disks)
                this._diskList.add_child(metricRow(disk.label, disk.value, 'ai-disk-row'));
        }
        this._processes = view.processes;
        this._showAllProcesses = false;
        this._renderProcesses();
    }

    _renderProcesses() {
        this._processList.destroy_all_children();
        const visible = this._showAllProcesses ? this._processes : this._processes.slice(0, 5);
        for (const process of visible)
            this._processList.add_child(processRow(`${process.name} (${process.pid})`, process.cpu, process.memory));
        this._processCaption.visible = this._processes.length === 0;
        this._processButton.reactive = this._processes.length > 0;
        this._processButton.visible = this._processes.length > 0;
        this._processButton.label = t('Показать все процессы');
    }

    async refreshTasks() {
        try {
            const response = await this._runtime.tasks();
            if (!this._disposed)
                this._renderTasks(response.tasks ?? []);
        } catch (_error) {
            if (!this._disposed)
                this._renderTasks([]);
        }
    }

    _renderTasks(tasks) {
        this._taskList.destroy_all_children();
        if (!tasks.length) {
            this._taskList.add_child(sidebarLabel(
                t('Последних действий пока нет.'),
                'ai-sidebar-caption',
            ));
            return;
        }
        for (const task of tasks.slice(0, 10)) {
            const button = new St.Button({
                label: taskRowLabel(task),
                style_class: 'ai-task-row',
                x_expand: true,
            });
            button.connect('clicked', () => this._showTaskDetail(task.task_id));
            this._taskList.add_child(button);
        }
    }

    async _showTaskDetail(taskId) {
        try {
            const task = await this._runtime.taskDetail(taskId);
            if (this._disposed)
                return;
            this._taskList.destroy_all_children();
            const back = new St.Button({label: t('← К списку'), style_class: 'ai-task-row'});
            back.connect('clicked', () => this.refreshTasks());
            this._taskList.add_child(back);
            const presentation = taskDetailPresentation(task);
            this._taskList.add_child(sidebarLabel(
                presentation.title,
                'ai-sidebar-title',
            ));
            this._taskList.add_child(sidebarLabel(
                presentation.counts,
                'ai-sidebar-caption',
            ));
            for (const reference of presentation.references) {
                this._taskList.add_child(sidebarLabel(
                    reference.text,
                    'ai-task-reference',
                    {wrap: true},
                ));
            }
        } catch (_error) {
            if (!this._disposed)
                this._renderTasks([]);
        }
    }

});

const Panel = GObject.registerClass(
class Panel extends St.Widget {
    _init(runtime, extensionDir, preferences) {
        super._init({
            style_class: 'ai-native-shell',
            reactive: true,
            layout_manager: new Clutter.FixedLayout(),
        });
        this._runtime = runtime;
        this._extensionDir = extensionDir;
        this._preferences = preferences;
        this._accentChangedId = 0;
        this.set_size(SHELL_WIDTH, DEFAULT_PANEL_HEIGHT);
        this._collapsed = false;
        this._collapsedTranslation = PANEL_WIDTH + PANEL_HORIZONTAL_MARGIN;

        this._content = new St.Widget({
            style_class: 'ai-panel-content',
            layout_manager: new Clutter.FixedLayout(),
        });
        this._content.set_position(TOGGLE_WIDTH, 0);
        this._content.set_size(PANEL_WIDTH, DEFAULT_PANEL_HEIGHT);
        this.add_child(this._content);

        this._toggle = new St.Button({style_class: 'ai-toggle', can_focus: true});
        this._toggleLabel = new St.Label({
            text: '›',
            style_class: 'ai-toggle-label',
            x_expand: true,
            y_expand: true,
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._toggle.set_child(this._toggleLabel);
        this._toggle.set_size(TOGGLE_WIDTH, 40);
        this._toggle.set_position(0, Math.floor((DEFAULT_PANEL_HEIGHT - 40) / 2));
        this._toggle.connect('clicked', () => this._togglePanel());
        this.add_child(this._toggle);
        this._buildTabs();
        this._applyAccentColor();
        this._accentChangedId = this._preferences.connect('changed::accent-color', () => {
            this._applyAccentColor();
        });
    }

    setPanelHeight(height) {
        this.set_size(SHELL_WIDTH, height);
        this._content.set_size(PANEL_WIDTH, height);
        this._toggle.set_position(0, Math.floor((height - 40) / 2));
        if (!this._views)
            return;
        this._views.set_size(PANEL_WIDTH, height - TAB_HEIGHT);
        [this._sidebar, this._workspace, this._settings].forEach(view => {
            view.set_size(PANEL_WIDTH, height - TAB_HEIGHT);
        });
    }

    _buildTabs() {
        this._tabs = new St.BoxLayout({style_class: 'ai-tabs', x_expand: true});
        this._tabs.set_position(0, 0);
        this._tabs.set_size(PANEL_WIDTH, TAB_HEIGHT);
        this._content.add_child(this._tabs);

        this._views = new St.Widget({
            layout_manager: new Clutter.FixedLayout(),
        });
        this._views.set_position(0, TAB_HEIGHT);
        this._views.set_size(PANEL_WIDTH, DEFAULT_PANEL_HEIGHT - TAB_HEIGHT);
        this._content.add_child(this._views);

        this._sidebar = new SidebarView(this._runtime);
        this._sidebar.set_position(0, 0);
        this._sidebar.set_size(PANEL_WIDTH, DEFAULT_PANEL_HEIGHT - TAB_HEIGHT);
        this._views.add_child(this._sidebar);
        this._workspace = new ChatView(
            this._runtime,
            taskId => this._openTaskLedger(taskId),
            () => this._openSoftwareCatalog(),
        );
        this._workspace.set_position(0, 0);
        this._workspace.set_size(PANEL_WIDTH, DEFAULT_PANEL_HEIGHT - TAB_HEIGHT);
        this._workspace.hide();
        this._views.add_child(this._workspace);
        this._settings = new SettingsView(this._runtime, this._extensionDir, this._preferences);
        this._settings.set_position(0, 0);
        this._settings.set_size(PANEL_WIDTH, DEFAULT_PANEL_HEIGHT - TAB_HEIGHT);
        this._settings.hide();
        this._views.add_child(this._settings);

        this._tabButtons = [
            new TabButton(t('Боковая панель'), 'view-sidebar-symbolic'),
            new TabButton(t('Рабочая область'), 'folder-symbolic'),
            new TabButton(t('Настройки'), 'preferences-system-symbolic'),
        ];
        const tabWidth = Math.floor((PANEL_WIDTH - 14) / this._tabButtons.length);
        this._tabButtons.forEach((button, index) => {
            button.set_width(tabWidth);
            button.set_height(TAB_HEIGHT - 3);
            button.connect('clicked', () => this._selectTab(index));
            this._tabs.add_child(button);
        });
        this._tabButtons.forEach(button => button.setAccentColor(this._currentAccentColor()));
        this._workspace.setAccentColor(this._currentAccentColor());
        this._selectTab(1);
        this.setPanelHeight(DEFAULT_PANEL_HEIGHT);
    }

    _currentAccentColor() {
        const selected = this._preferences.get_string('accent-color');
        return ACCENT_COLORS.find(option => option.id === selected)?.color ?? null;
    }

    _applyAccentColor() {
        const color = this._currentAccentColor();
        this._toggle.set_style(color ? `background-color: ${color};` : '');
        this._tabButtons?.forEach(button => button.setAccentColor(color));
        this._workspace?.setAccentColor(color);
    }

    _selectTab(index) {
        this._selectedTab = index;
        const views = [this._sidebar, this._workspace, this._settings];
        views.forEach((view, viewIndex) => view.visible = viewIndex === index);
        this._tabButtons.forEach((button, buttonIndex) => button.setActive(buttonIndex === index));
        if (index === 0)
            this._sidebar.refresh();
    }

    _openTaskLedger(taskId) {
        this._selectTab(0);
        this._sidebar.openTaskLedger(taskId);
    }

    _openSoftwareCatalog() {
        this._selectTab(2);
        this._settings.openSoftwareCatalog();
    }

    _togglePanel() {
        this._collapsed = !this._collapsed;
        this._toggleLabel.set_text(this._collapsed ? '‹' : '›');
        const target = this._collapsed ? this._collapsedTranslation : 0;
        const toggleTarget = this._collapsed ? -4 : 0;
        this.ease({
            translation_x: target,
            duration: TOGGLE_DURATION,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => {
                // Keep the final position exact even if Shell interrupts the
                // transition during a monitor/layout update.
                this.translation_x = target;
            },
        });
        this._toggle.ease({
            translation_x: toggleTarget,
            duration: TOGGLE_DURATION,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => {
                this._toggle.translation_x = toggleTarget;
            },
        });
    }
});

export default class AiNativeLinuxExtension extends Extension {
    _detachPanel() {
        if (this._monitorChangedId) {
            Main.layoutManager.disconnect(this._monitorChangedId);
            this._monitorChangedId = 0;
        }
        if (this._panel?._accentChangedId) {
            this._preferences.disconnect(this._panel._accentChangedId);
            this._panel._accentChangedId = 0;
        }
        this._panel?.destroy();
        this._panel = null;
    }

    _changeLanguage() {
        setLanguage(this._preferences.get_string('interface-language'));
        const tab = this._panel?._selectedTab ?? 2;
        const draft = this._panel?._workspace?._entry?.get_text() ?? '';
        const attachment = this._panel?._workspace?._attachments?.snapshotReady() ?? null;
        const documentMode = this._panel?._workspace?._activeDocument?.snapshotMode() ?? null;
        this._detachPanel();
        try {
            this._attachPanel();
            this._panel._selectTab(tab);
            this._panel._workspace?._entry?.set_text(draft);
            this._panel._workspace?._attachments?.restoreReady(attachment);
            if (documentMode !== null) this._panel._workspace?._activeDocument?.restoreMode(documentMode);
        } catch (error) {
            this._detachPanel();
            this._attachFallback(error);
        }
    }

    _attachPanel() {
        this._panel = new Panel(this._runtime, this.dir, this._preferences);
        Main.layoutManager.addChrome(this._panel, {trackFullscreen: false, affectsStruts: false});
        this._monitorChangedId = Main.layoutManager.connect('monitors-changed', () => this._positionPanel());
        this._positionPanel();
    }

    _attachFallback(error) {
        logError(error, 'AI-native Linux: panel construction failed');
        // Keep the extension ACTIVE even when a single Shell API changes.  A
        // visible fallback makes the failure diagnosable and avoids leaving a
        // stale ERROR state with no UI at all.
        this._panel = new St.Button({
            label: t('AI-native Linux: ошибка панели'),
            style_class: 'ai-native-fallback',
            reactive: true,
        });
        this._panel.connect('clicked', () => log('AI-native Linux: fallback is alive'));
        Main.layoutManager.addChrome(this._panel, {trackFullscreen: false, affectsStruts: false});
        const monitor = Main.layoutManager.primaryMonitor;
        if (monitor)
            this._panel.set_position(monitor.x + monitor.width - 330, monitor.y + 24);
    }

    enable() {
        try {
            this._theme = St.ThemeContext.get_for_stage(global.stage).get_theme();
            this._stylesheet = this.dir.get_child('stylesheet.css');
            if (this._stylesheet) {
                this._theme.load_stylesheet(this._stylesheet);
                this._stylesheetLoaded = true;
            }
        } catch (error) {
            // A theme parser/API mismatch must not prevent the native panel
            // from loading.  GNOME will log the style error, while the panel
            // remains usable with its safe default theme.
            logError(error, 'AI-native Linux: stylesheet load failed');
            this._stylesheetLoaded = false;
            this._stylesheet = null;
            this._theme = null;
        }
        this._runtime = new RuntimeClient();
        this._preferences = this.getSettings();
        notificationSettings = this._preferences;
        loadLanguageCatalogs(this.dir);
        setLanguage(this._preferences.get_string('interface-language'));
        this._languageChangedId = this._preferences.connect('changed::interface-language', () => this._changeLanguage());
        try {
            this._attachPanel();
        } catch (error) {
            this._attachFallback(error);
        }
    }

    _positionPanel() {
        const monitor = Main.layoutManager.primaryMonitor;
        if (!monitor || !this._panel)
            return;
        const height = Math.min(
            MAX_PANEL_HEIGHT,
            Math.max(MIN_PANEL_HEIGHT, Math.round(monitor.height * 0.52)),
        );
        this._panel.setPanelHeight(height);
        this._panel.set_position(
            monitor.x + monitor.width - PANEL_WIDTH - PANEL_HORIZONTAL_MARGIN - TOGGLE_WIDTH,
            monitor.y + monitor.height - height - PANEL_BOTTOM_MARGIN,
        );
        // Keep only the toggle visible when collapsed.  The extra margin is
        // intentional: translating by PANEL_WIDTH alone leaves the panel's
        // right margin visible on every resolution.
        this._collapsedTranslation = PANEL_WIDTH + PANEL_HORIZONTAL_MARGIN;
        this._panel.translation_x = this._collapsed ? this._collapsedTranslation : 0;
        this._panel._toggle.translation_x = this._collapsed ? -4 : 0;
    }

    disable() {
        if (this._languageChangedId) {
            this._preferences.disconnect(this._languageChangedId);
            this._languageChangedId = 0;
        }
        this._detachPanel();
        this._runtime?.destroy();
        if (this._stylesheetLoaded && this._stylesheet) {
            this._theme.unload_stylesheet(this._stylesheet);
            this._stylesheetLoaded = false;
        }
        this._stylesheet = null;
        this._theme = null;
        this._panel = null;
        this._runtime = null;
        if (notificationSettings === this._preferences)
            notificationSettings = null;
        this._preferences = null;
    }
}
