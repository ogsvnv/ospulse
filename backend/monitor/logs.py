from .models import LogEvent


def record_command_event(command, status, message, details=None):
    """Persist a command lifecycle event once, even if a callback is retried."""
    event_status = {'queued': 'info', 'updating': 'running'}.get(status, status)
    LogEvent.objects.get_or_create(
        event_key=f'{command.pk}:{status}',
        defaults={
            'host': command.host,
            'event_type': (
                'agent_update'
                if command.command_type == 'UPDATE_AGENT'
                else 'agent_command'
            ),
            'status': event_status,
            'message': message[:512],
            'details': details or {},
        },
    )


def command_event_message(command, status):
    errors = {
        'update_timeout': 'Истекло время ожидания завершения обновления.',
        'delivery_timeout': 'Агент не подтвердил получение команды после нескольких попыток.',
    }
    error = errors.get(command.error, command.error or 'причина не указана')
    host = command.host.name
    label = command.get_command_type_display()
    target = command.params.get('target_version', '')
    current = command.host.agent_version or 'неизвестна'

    if command.command_type == 'UPDATE_AGENT':
        if status == 'queued':
            return (
                f'Обновление клиента поставлено в очередь на сервере {host} '
                f'({current} → {target or "—"}).'
            )
        if status == 'updating':
            return (
                f'Запущено обновление клиента на сервере {host} '
                f'({current} → {target or "—"}).'
            )
        if status == 'success':
            version = command.result.get('agent_version') or target or 'целевая версия'
            return f'Обновление клиента на сервере {host} завершилось успешно: {version}.'
        if status == 'error':
            return f'Обновление клиента на сервере {host} завершилось с ошибкой: {error}'

    states = {
        'queued': 'поставлена в очередь',
        'success': 'выполнена',
        'error': error if command.error else 'ошибка',
        'warning': error if command.error else 'предупреждение',
        'info': 'обновлена',
    }
    return f'{label} на сервере {host}: {states.get(status, status)}.'
