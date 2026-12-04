import {t} from './i18n.js';
const ACTIVITY_LABELS = Object.freeze({
    get 'documents.search'() { return t('Поиск документов'); },
    get 'files.copy'() { return t('Копирование файлов'); },
    get 'documents.scan'() { return t('Сканирование документов'); },
    get 'documents.ocr'() { return t('Распознавание документов'); },
});

const TASK_STATE_LABELS = Object.freeze({
    get planned() { return t('запланировано'); },
    get running() { return t('выполняется'); },
    get awaiting_approval() { return t('ожидает подтверждения'); },
    get interrupted() { return t('прервано'); },
    get completed() { return t('завершено'); },
    get completed_with_skips() { return t('завершено с пропусками'); },
    get failed() { return t('не выполнено'); },
    get cancelled() { return t('отменено'); },
});

const SCHEDULER_LABELS = Object.freeze({
    get idle() { return t('ожидание'); },
    get updating() { return t('обновление'); },
    get paused_load() { return t('пауза из-за нагрузки'); },
    get degraded() { return t('ограниченный режим'); },
});

const RUNTIME_ERROR_MESSAGES = Object.freeze({
    get runtime_unavailable() { return t('Ядро не запущено или недоступно.'); },
    get runtime_timeout() { return t('Ядро не ответило вовремя.'); },
    get service_unavailable() { return t('Нужный компонент ядра сейчас недоступен.'); },
    get workspace_model_busy() { return t('Модель занята ответом по странице. Повторите после завершения.'); },
    get workspace_busy() { return t('Рабочая область занята. Повторите позже.'); },
    get intent_compiler_unavailable() { return t('Понимание естественных запросов сейчас недоступно.'); },
    get invalid_request() { return t('Запрос не удалось обработать.'); },
    get secure_transport_required() { return t('Действие требует защищённого соединения.'); },
    get task_action_not_available() { return t('Это действие сейчас недоступно.'); },
});

function safeArray(value) {
    return Array.isArray(value) ? value : [];
}

function safeCount(value) {
    return Number.isInteger(value) && value >= 0 ? value : 0;
}

function safeText(value, fallback = '—') {
    return typeof value === 'string' && value.length > 0 ? value : fallback;
}

export function compilationMessage(compilation) {
    if (compilation?.state === 'ready' && typeof compilation.plan?.plan_id === 'string')
        return null;
    return safeText(
        compilation?.clarification_question,
        t('Не удалось надёжно подготовить план. Уточните запрос.'),
    );
}

export function executionPresentation(result) {
    if (result?.state === 'awaiting_approval' && result.approval_request)
        return {kind: 'approval', request: result.approval_request};
    if (result?.state === 'cancelled')
        return {kind: 'message', text: t('Действие отменено.')};
    if (result?.state !== 'completed')
        return {kind: 'message', text: t('Задачу не удалось выполнить.')};

    const lines = [];
    for (const step of safeArray(result.steps)) {
        const output = step?.output;
        if (!output)
            continue;
        if (Array.isArray(output.results)) {
            const resultCount = Number.isInteger(output.result_count)
                ? output.result_count
                : output.results.length;
            lines.push(t`Найдено файлов: ${resultCount}`);
            for (const item of output.results.slice(0, 20))
                lines.push(safeText(item?.path));
            if (output.results.length > 20)
                lines.push(t`…и ещё ${output.results.length - 20}`);
        } else if (Array.isArray(output.copied_paths)) {
            const copiedCount = Number.isInteger(output.copied_count)
                ? output.copied_count
                : output.copied_paths.length;
            lines.push(t`Скопировано файлов: ${copiedCount}`);
            lines.push(t`Папка: ${safeText(output.destination)}`);
        }
    }
    return {kind: 'message', text: lines.length ? lines.join('\n') : t('Готово.')};
}

export function approvalPresentation(request) {
    const itemCount = safeCount(request?.item_count);
    const names = safeArray(request?.item_names)
        .filter(name => typeof name === 'string' && name.length > 0)
        .slice(0, 5);
    const lines = [
        t`Скопировать файлов: ${itemCount}`,
        t`Назначение: ${safeText(request?.destination)}`,
    ];
    if (names.length)
        lines.push(t`Файлы: ${names.join(', ')}${itemCount > names.length ? '…' : ''}`);
    return {
        title: t('ТРЕБУЕТСЯ ПОДТВЕРЖДЕНИЕ · R1'),
        details: lines.join('\n'),
        confirmLabel: t('Подтвердить'),
        cancelLabel: t('Отменить'),
    };
}

export function runtimeErrorMessage(code) {
    if (typeof code !== 'string')
        return t('Ядро временно недоступно.');
    return RUNTIME_ERROR_MESSAGES[code] ?? t('Задачу не удалось выполнить.');
}

export function systemPresentation(health, capabilities, index) {
    const scheduler = index?.scheduler ?? {};
    return {
        runtime: health?.status === 'ok' ? t('подключено') : t('недоступно'),
        capabilities: `${safeArray(capabilities?.capabilities).length}`,
        index: t`${safeCount(index?.content_index?.sources)} документов · ${safeCount(index?.catalog?.entries)} файлов`,
        scheduler: t`${schedulerLabel(scheduler.state)} · очередь ${safeCount(scheduler.queued)}`,
    };
}

export function systemUpdatePresentation(result) {
    const countValid = Number.isInteger(result?.available_count) && result.available_count >= 0;
    const stateValid = ['updates_available', 'up_to_date'].includes(result?.state);
    if (result?.supported !== true || !countValid || !stateValid) {
        return {
            available: false,
            openManager: true,
            message: t('Проверка в панели недоступна. Открываю менеджер обновлений.'),
        };
    }
    const count = result.available_count;
    if (count === 0 && result.cache_stale !== true) {
        return {
            available: true,
            openManager: false,
            message: t('Обновлений нет — система актуальна.'),
        };
    }
    if (count === 0) {
        return {
            available: true,
            openManager: true,
            message: t('Список пакетов нужно обновить. Открываю менеджер обновлений.'),
        };
    }
    const securityCount = Number.isInteger(result.security_count) && result.security_count > 0
        ? Math.min(count, result.security_count)
        : 0;
    return {
        available: true,
        openManager: true,
        message: t`Доступно обновлений: ${count}.` +
            (securityCount ? t` Из них обновлений безопасности: ${securityCount}.` : '') +
            t(' Открываю менеджер обновлений.'),
    };
}

export function securityPresentation(snapshot) {
    const module = snapshot?.module ?? {};
    const posture = snapshot?.posture ?? {};
    const ready = module.state === 'ready';
    const verdict = posture.verdict;
    const summary = !ready
        ? {label: t('Недоступен'), style: 'neutral'}
        : verdict === 'findings_detected'
        ? {label: t('Требует внимания'), style: 'error'}
        : verdict === 'no_findings'
            ? {label: t('Системных замечаний нет'), style: 'connected'}
            : {label: t('Неполные данные'), style: 'neutral'};
    const checkLabels = {
        security_updates: t('Обновления безопасности'),
        firewall: t('Сетевой экран'),
        apparmor: 'AppArmor',
        listening_ports: t('Открытые порты'),
        autostart: t('Автозапуск'),
        scanner_rules: t('Правила сканирования'),
    };
    const stateLabels = {
        healthy: [t('Норма'), 'connected'],
        finding: [t('Внимание'), 'error'],
        unknown: [t('Нет данных'), 'neutral'],
    };
    const checks = safeArray(posture.observations).slice(0, 8).map(item => {
        const [status, style] = stateLabels[item?.state] ?? stateLabels.unknown;
        if (item?.check_id === 'scanner_rules' && item?.state === 'healthy') {
            return {
                title: checkLabels.scanner_rules,
                detail: item?.reason_code === 'clamd_and_local_rules'
                    ? t('Локальные правила и ClamAV настроены. Доступность движка и актуальность баз здесь не проверяются.')
                    : t('Локальные правила подключены. Доступность ClamAV и актуальность баз здесь не проверяются.'),
                status: t('Правила подключены'), style: 'neutral',
            };
        }
        const count = Number.isInteger(item?.count) && item.count >= 0
            ? t` · объектов: ${item.count}`
            : '';
        return {
            title: checkLabels[item?.check_id] ?? t('Проверка системы'),
            detail: t`Уровень: ${safeText(item?.severity, 'info')}${count}`,
            status,
            style,
        };
    });
    const engine = module.engine;
    if (engine && typeof engine === 'object') {
        const version = typeof engine.version === 'string' && /^[A-Za-z0-9.+_-]{1,32}$/.test(engine.version)
            ? engine.version : null;
        const database = typeof engine.signature_version === 'string' && /^[0-9]{1,12}$/.test(engine.signature_version)
            ? engine.signature_version : null;
        const date = typeof engine.signature_date === 'string' && /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(engine.signature_date)
            ? engine.signature_date : null;
        const status = engine.state === 'available' ? t('Доступен')
            : engine.state === 'not_configured' ? t('Не настроен')
            : engine.state === 'unavailable' ? t('Недоступен') : t('Нет данных');
        const freshness = engine.signature_state === 'stale' ? t('База устарела')
            : engine.signature_state === 'recent' ? t('Дата базы недавняя') : t('Актуальность базы неизвестна');
        const details = [version ? t`Версия: ${version}` : t('Версия неизвестна'),
            database ? t`База: ${database}` : t('Версия базы неизвестна'),
            date ? t`Дата базы: ${date}` : t('Дата базы неизвестна'), freshness];
        checks.push({title: 'ClamAV', detail: details.join(' · '), status,
            style: engine.state === 'available' && engine.signature_state === 'recent' ? 'connected'
                : engine.state === 'unavailable' || engine.signature_state === 'stale' ? 'error' : 'neutral'});
    }
    const findings = safeArray(snapshot?.findings?.findings).slice(0, 10).map(item => ({
        findingId: Number.isInteger(item?.finding_id) ? item.finding_id : null,
        title: safeText(item?.classification, t('Подозрительный файл')),
        detail: safeText(item?.relative_path, t('Путь недоступен')),
        relativePath: safeText(item?.relative_path, t('Путь недоступен')),
        sizeBytes: safeCount(item?.size_bytes),
        status: safeText(item?.severity, 'unknown').toUpperCase(),
        style: ['high', 'critical'].includes(item?.severity) ? 'error' : 'neutral',
    }));
    const recovery = safeArray(snapshot?.quarantine?.recovery_items)
        .filter(item => ['committing', 'restoring'].includes(item?.state))
        .slice(0, 10).map(item => ({
            quarantineId: safeText(item?.quarantine_id, ''),
            findingId: Number.isInteger(item?.finding_id) ? item.finding_id : null,
            title: t('Нужна ручная проверка'),
            detail: t`${safeText(item?.relative_path, t('Путь недоступен'))} · перемещение прервано; состояние файла требует проверки.`,
            relativePath: safeText(item?.relative_path, t('Путь недоступен')),
            sizeBytes: safeCount(item?.size_bytes), status: t('ПРЕРВАНО'),
            style: 'error', canRestore: false,
        })).filter(item => item.quarantineId);
    const quarantine = [...recovery, ...safeArray(snapshot?.quarantine?.items).slice(0, 10).map(item => ({
        quarantineId: safeText(item?.quarantine_id, ''),
        findingId: Number.isInteger(item?.finding_id) ? item.finding_id : null,
        title: t('Изолированный объект'),
        detail: safeText(item?.relative_path, t('Путь недоступен')),
        relativePath: safeText(item?.relative_path, t('Путь недоступен')),
        sizeBytes: safeCount(item?.size_bytes),
        status: t('В КАРАНТИНЕ'),
        style: 'neutral',
        canRestore: item?.state === undefined || item.state === 'quarantined',
    })).filter(item => item.quarantineId)].slice(0, 10);
    return {
        available: ready,
        moduleVersion: safeText(module.module_version),
        summary,
        checks,
        findings,
        quarantine,
    };
}

export function securityScanPresentation(result) {
    const scanned = safeCount(result?.scanned_files);
    const threats = safeCount(result?.threat_files);
    const skipped = safeCount(result?.skipped_files);
    if (result?.verdict === 'malware_detected') {
        return {
            title: t('Обнаружены угрозы'),
            detail: t`Проверено: ${scanned} · угроз: ${threats} · пропущено: ${skipped}` +
                (result?.status !== 'completed' ? t(' · проверка неполная') : ''),
            style: 'error',
        };
    }
    if (result?.status === 'completed' && result?.verdict === 'no_threat_detected') {
        return {
            title: t('Угроз не обнаружено'),
            detail: t`Проверено файлов: ${scanned} · пропущено: ${skipped}`,
            style: 'connected',
        };
    }
    return {
        title: t('Проверка завершена частично'),
        detail: t`Проверено: ${scanned} · неизвестно: ${safeCount(result?.unknown_files)} · пропущено: ${skipped}`,
        style: 'neutral',
    };
}

export function securityJobPresentation(job) {
    const state = typeof job?.state === 'string' ? job.state : 'failed';
    const scanned = safeCount(job?.scanned_files);
    const bytes = formatBytes(safeCount(job?.scanned_bytes));
    const threats = safeCount(job?.threat_files);
    const skipped = safeCount(job?.skipped_files);
    const elapsed = safeCount(job?.elapsed_seconds);
    if (['queued', 'running', 'cancelling'].includes(state)) {
        const title = state === 'queued'
            ? t('Проверка ожидает запуска')
            : state === 'cancelling'
                ? t('Проверка отменяется')
                : t('Проверка выполняется');
        return {
            final: false,
            title,
            detail: t`Проверено: ${scanned} · ${bytes} · угроз: ${threats} · ${elapsed} с`,
            style: 'neutral',
        };
    }
    const result = securityScanPresentation({
        status: state,
        verdict: job?.verdict,
        scanned_files: scanned,
        threat_files: threats,
        unknown_files: job?.unknown_files,
        skipped_files: skipped,
    });
    if (state === 'cancelled') {
        return {
            final: true,
            title: threats > 0 ? t('Проверка отменена; обнаружены угрозы') : t('Проверка отменена'),
            detail: t`Проверено: ${scanned} · ${bytes} · пропущено: ${skipped}` +
                (threats > 0 ? t` · угроз: ${threats}` : ''),
            style: threats > 0 ? 'error' : 'neutral',
        };
    }
    if (state === 'failed') {
        return {
            final: true,
            title: t('Проверка завершилась ошибкой'),
            detail: t`Проверено файлов: ${scanned}` + (threats > 0 ? t` · угроз: ${threats}` : ''),
            style: 'error',
        };
    }
    return {...result, final: true};
}

export function monitorPresentation(snapshot) {
    if (snapshot?.supported !== true) {
        return {
            available: false,
            cpu: {value: null, detail: t('модуль недоступен')},
            memory: {value: null, detail: t('модуль недоступен')},
            battery: {value: null, detail: t('не обнаружена')},
            disks: [],
            processes: [],
            summary: t('системные метрики недоступны'),
        };
    }
    const cpu = snapshot.cpu ?? {};
    const memory = snapshot.memory ?? {};
    const battery = snapshot.battery ?? {};
    const cpuTemperature = formatTemperature(cpu.temperature_celsius);
    const load = safeArray(cpu.load_average).slice(0, 3).map(value =>
        formatLoadPercent(value, cpu.logical_cpus),
    );
    const topology = [
        Number.isInteger(cpu.physical_cores) ? t`ядер ${cpu.physical_cores}` : '',
        Number.isInteger(cpu.logical_cpus) ? t`потоков ${cpu.logical_cpus}` : '',
        Number.isInteger(cpu.packages) ? t`пакетов ${cpu.packages}` : '',
    ].filter(Boolean).join(' · ');
    const cpuDetails = [
        cpuTemperature,
        load.length ? t`Нагрузка 1/5/15 мин: ${load.join(' / ')}` : '',
        topology,
    ].filter(Boolean).join(' · ') || t('датчики недоступны');
    const usedMemory = safeCount(memory.used_bytes);
    const totalMemory = safeCount(memory.total_bytes);
    const swapUsed = safeCount(memory.swap_used_bytes);
    const swapTotal = safeCount(memory.swap_total_bytes);
    const channelMode = safeText(memory.channel_mode, 'unknown');
    const channelLabel = {
        single: t('одноканальная'),
        dual: t('двухканальная'),
        triple: t('трёхканальная'),
        quad: t('четырёхканальная'),
        multi: t('многоканальная'),
        unknown: t('канальность неизвестна'),
    }[channelMode] ?? channelMode;
    const memoryDetails = totalMemory > 0
        ? t`${formatBytes(usedMemory)} из ${formatBytes(totalMemory)}` +
            (swapTotal > 0 ? ` · swap ${formatBytes(swapUsed)}` : '') +
            ` · ${channelLabel}`
        : t('данные недоступны');
    const batteryDetails = battery.present === true
        ? [batteryStatusLabel(battery.status), formatTemperature(battery.temperature_celsius)]
            .filter(Boolean).join(' · ')
        : t('не обнаружена');
    const uptime = formatDuration(snapshot.uptime_seconds);
    return {
        available: true,
        cpu: {value: safePercent(cpu.usage_percent), detail: cpuDetails},
        memory: {value: safePercent(memory.usage_percent), detail: memoryDetails},
        battery: {
            value: battery.present === true ? safePercent(battery.percent) : null,
            detail: batteryDetails,
        },
        disks: safeArray(snapshot.disks).slice(0, 16).map(disk => ({
            label: diskLabel(disk),
            value: t`${formatBytes(safeCount(disk?.free_bytes))} из ${formatBytes(safeCount(disk?.total_bytes))}`,
        })),
        processes: safeArray(snapshot.processes).slice(0, 20).map(process => ({
            pid: safeCount(process?.pid),
            name: safeText(process?.name, `PID ${safeCount(process?.pid)}`),
            cpu: `${safePercent(process?.cpu_percent) ?? 0}%`,
            memory: formatBytes(safeCount(process?.memory_bytes)),
        })),
        summary: uptime ? t`работает ${uptime}` : t('данные обновлены'),
    };
}

function diskLabel(disk) {
    const mount = safeText(disk?.mount_point, t('неизвестно'));
    const windowsDrive = mount.match(/^([A-Za-z]):(?:\\|$)/);
    if (windowsDrive)
        return t`Диск ${windowsDrive[1].toUpperCase()}`;
    const source = typeof disk?.source === 'string' ? disk.source : '';
    const sourceName = source.split('/').filter(Boolean).pop();
    return t`Диск ${sourceName || mount}`;
}

function formatLoadPercent(value, logicalCpus) {
    if (typeof value !== 'number' || !Number.isFinite(value))
        return '—';
    const cpus = Number.isInteger(logicalCpus) && logicalCpus > 0 ? logicalCpus : 1;
    return `${Math.round(Math.max(0, value) / cpus * 100)}%`;
}

export function formatBytes(value) {
    const bytes = safeCount(value);
    if (bytes >= 1024 ** 3)
        return t`${(bytes / 1024 ** 3).toFixed(1)} ГБ`;
    if (bytes >= 1024 ** 2)
        return t`${Math.round(bytes / 1024 ** 2)} МБ`;
    if (bytes >= 1024)
        return t`${Math.round(bytes / 1024)} КБ`;
    return t`${bytes} Б`;
}

function safePercent(value) {
    return typeof value === 'number' && Number.isFinite(value)
        ? Math.round(Math.max(0, Math.min(100, value)))
        : null;
}

function formatTemperature(value) {
    return typeof value === 'number' && Number.isFinite(value)
        ? `${Math.round(value)}°C`
        : '';
}

function batteryStatusLabel(status) {
    return {
        charging: t('заряжается'),
        discharging: t('от батареи'),
        full: t('заряжена'),
        'not charging': t('не заряжается'),
        mixed: t('смешанное состояние'),
    }[status] ?? t('состояние неизвестно');
}

function formatDuration(seconds) {
    if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0)
        return '';
    const totalMinutes = Math.floor(seconds / 60);
    const days = Math.floor(totalMinutes / 1440);
    const hours = Math.floor(totalMinutes % 1440 / 60);
    const minutes = totalMinutes % 60;
    if (days > 0)
        return t`${days} д. ${hours} ч.`;
    if (hours > 0)
        return t`${hours} ч. ${minutes} мин.`;
    return t`${minutes} мин.`;
}

export function taskRowLabel(task) {
    return `${activityLabel(task?.activity)} · ${taskStateLabel(task?.state)} · ` +
        t`${safeCount(task?.processed_count)} обработано · ${safeCount(task?.skipped_count)} пропущено`;
}

export function taskDetailPresentation(task) {
    return {
        title: `${activityLabel(task?.activity)} · ${taskStateLabel(task?.state)}`,
        counts: t`Обработано: ${safeCount(task?.processed_count)} · ` +
            t`успешно: ${safeCount(task?.succeeded_count)} · ` +
            t`пропущено: ${safeCount(task?.skipped_count)}`,
        references: safeArray(task?.references).map(reference => ({
            text: `${safeText(reference?.display_name)}${reference?.available ? '' : t(' · недоступен')}\n${safeText(reference?.locator)}`,
            available: reference?.available === true,
        })),
    };
}

export function activityLabel(activity) {
    return ACTIVITY_LABELS[activity] ?? t('Системная задача');
}

export function taskStateLabel(state) {
    return TASK_STATE_LABELS[state] ?? t('неизвестно');
}

export function schedulerLabel(state) {
    return SCHEDULER_LABELS[state] ?? t('нет данных');
}
