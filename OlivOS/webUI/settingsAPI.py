# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/webUI/settingsAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   WebUI 设置中心与 Raw JSON 校验编辑器 REST 接口
'''

from urllib.parse import urlsplit

from flask import g, jsonify, request

import olivos_booter
from OlivOS.core.boot import bootSettingsAPI
from OlivOS.core.L10N import L10NAPI

from . import tkBridgeAPI

PROXY_HEADERS = (
    'Forwarded',
    'X-Forwarded-For',
    'X-Real-IP',
    'X-Forwarded-Host',
    'X-Forwarded-Proto',
    'X-Forwarded-Port',
    'CF-Connecting-IP',
    'True-Client-IP',
    'Via',
)


def _viewer_info(host):
    peer_host = (request.remote_addr or '').strip()
    peer_loopback = tkBridgeAPI._loopback((peer_host, 0))
    viewer_host, viewer_port, viewer_scheme = _viewer_endpoint()
    effective_host = str((host.config or {}).get('host') or '127.0.0.1').strip()
    raw_effective_port = (host.config or {}).get('port')
    effective_port = (
        raw_effective_port
        if type(raw_effective_port) is int and 1 <= raw_effective_port <= 65535
        else None
    )
    has_proxy_header = any(bool(request.headers.get(name, '').strip()) for name in PROXY_HEADERS)
    https_request = bool(request.is_secure or viewer_scheme == 'https')
    viewer_is_non_loopback = bool(viewer_host) and not bootSettingsAPI.is_loopback_host(viewer_host)
    non_loopback_host_on_loopback_bind = (
        viewer_is_non_loopback and bootSettingsAPI.is_loopback_host(effective_host)
    )
    implicit_std_port_mismatch = (
        viewer_port is None and viewer_is_non_loopback and effective_port not in (None, 80, 443)
    )
    explicit_port_mismatch = (
        viewer_port is not None and effective_port is not None and int(viewer_port) != int(effective_port)
    )
    proxied = bool(
        has_proxy_header
        or https_request
        or non_loopback_host_on_loopback_bind
        or implicit_std_port_mismatch
        or explicit_port_mismatch
    )
    loopback = (not proxied) and peer_loopback
    return {
        'loopback': loopback,
        'proxied': proxied,
        'peer_loopback': peer_loopback,
        'peer_host': peer_host,
    }


def _viewer_endpoint():
    raw_host = request.host or ''
    scheme = 'https' if request.is_secure else 'http'
    forwarded_proto = request.headers.get('X-Forwarded-Proto', '')
    if forwarded_proto:
        first_proto = forwarded_proto.split(',', 1)[0].strip().lower()
        if first_proto in ('http', 'https'):
            scheme = first_proto
    try:
        parsed = urlsplit(f'{scheme}://{raw_host}')
        hostname = parsed.hostname or ''
        port = parsed.port
    except ValueError:
        return '', None, scheme
    return hostname, port, scheme


def _restart_info():
    runtime = olivos_booter.runtime_info()
    return {
        'supported': bool(runtime.get('restart_supported')),
        'ready': bool(runtime.get('ready')),
    }


def _check_auth_revision(host):
    with host.lock:
        if not host.credentials or g.webui_auth_revision != host.credentials['revision']:
            return jsonify(error=L10NAPI.t('The password has been updated; please sign in again')), 401
    return None


def _paths(host):
    basic_path = getattr(host, 'basic_conf_path', host.root / 'conf/basic.json')
    patch_path = getattr(host, 'patch_conf_path', host.root / 'conf/config.json')
    return basic_path, patch_path


def _parse_confirm_flag(body, name):
    if name not in body:
        return False
    value = body[name]
    if type(value) is not bool:
        raise ValueError(L10NAPI.t('Field [{0}] must be a boolean', name))
    return value


def _build_restart_redirect(host, viewer, merged_conf, network_addresses=None):
    viewer_host, viewer_port, viewer_scheme = _viewer_endpoint()
    old_enable, old_host, _old_port = bootSettingsAPI._extract_webui_state(host.boot_config)
    new_enable, new_host, new_port = bootSettingsAPI._extract_webui_state(merged_conf)
    if not isinstance(host.boot_config, dict) or not host.boot_config:
        old_host = host.config.get('host', old_host)
    effective_port = host.config.get('port', 20480)
    runtime_configured_port = getattr(host, 'configured_port', effective_port)
    port_env_overridden = bootSettingsAPI.resolve_env_override('webui.port') is not None
    del old_enable
    return bootSettingsAPI.compute_restart_redirect(
        viewer_host=viewer_host,
        viewer_port=viewer_port,
        viewer_scheme=viewer_scheme,
        proxied=viewer['proxied'],
        old_host=old_host,
        new_host=new_host,
        effective_port=effective_port,
        configured_port=new_port,
        runtime_configured_port=runtime_configured_port,
        port_env_overridden=port_env_overridden,
        new_enable=new_enable,
        network_addresses=network_addresses,
    )


def _pending_count(items):
    return sum(1 for item in items.values() if item.get('pending_restart'))


def _make_confirm_gate(
    *,
    viewer_host,
    confirm_warnings,
    confirm_dangerous,
    confirm_remote_lockout,
    confirm_non_loopback=None,
    proxied=False,
    peer_host='',
):
    access_host = peer_host if (proxied and peer_host) else viewer_host

    def gate(current_merged, new_merged, validation):
        dangerous = validation['dangerous_changes']
        warnings = validation['warnings']
        old_enable, old_host, _old_port = bootSettingsAPI._extract_webui_state(current_merged)
        new_enable, new_host, _new_port = bootSettingsAPI._extract_webui_state(new_merged)

        requires = []
        primary_code = None
        primary_message = None

        if dangerous and not confirm_dangerous:
            requires.append('confirm_dangerous')
            primary_code = 'confirm_dangerous_required'
            primary_message = L10NAPI.t('Dangerous config changes require explicit confirmation before saving')

        if (
            confirm_non_loopback is not None
            and new_enable
            and not bootSettingsAPI.is_loopback_host(new_host)
            and old_host != new_host
            and not confirm_non_loopback
        ):
            requires.append('confirm_non_loopback')
            if primary_code is None:
                primary_code = 'confirm_non_loopback_required'
                primary_message = L10NAPI.t(
                    'Binding WebUI to a non-loopback address requires plaintext HTTP risk confirmation'
                )

        if (
            bootSettingsAPI.would_lose_current_access(
                access_host, old_host, new_host, old_enable=old_enable, new_enable=new_enable,
            )
            and not confirm_remote_lockout
        ):
            requires.append('confirm_remote_lockout')
            if primary_code is None:
                primary_code = 'confirm_remote_lockout_required'
                primary_message = L10NAPI.t(
                    'This change may disconnect your current WebUI address; confirm to continue'
                )

        if warnings and not confirm_warnings:
            requires.append('confirm_warnings')
            if primary_code is None:
                primary_code = 'confirm_warnings_required'
                primary_message = L10NAPI.t('Config warnings require confirmation before saving')

        if requires:
            raise bootSettingsAPI.SettingsConfirmRequiredError(
                primary_message,
                primary_code,
                requires,
                validation,
                dangerous_changes=dangerous,
            )

    return gate


def _validation_error_response(error):
    result = error.result
    return jsonify(
        error=str(error),
        code='validation_failed',
        errors=result['errors'],
        warnings=result['warnings'],
        dangerous_changes=result['dangerous_changes'],
    ), 400


def _confirm_error_response(error):
    return jsonify(
        error=str(error),
        code=error.code,
        requires_confirm=error.requires_confirm,
        errors=error.validation['errors'],
        warnings=error.validation['warnings'],
        dangerous_changes=error.dangerous_changes,
    ), 400


def register_routes(host):
    app = host.app

    @app.get('/api/settings')
    def settings_get():
        basic_path, patch_path = _paths(host)
        state = bootSettingsAPI.read_settings_state(
            basic_conf_path=basic_path,
            patch_conf_path=patch_path,
            root_path=host.root,
            runtime_webui=host.config,
            runtime_boot_config=host.boot_config,
            runtime_webui_configured_port=getattr(host, 'configured_port', None),
            runtime_startup_boot_config=getattr(host, 'startup_boot_config', None),
        )
        viewer = _viewer_info(host)
        restart_redirect = _build_restart_redirect(
            host,
            viewer,
            state['merged_config'],
            network_addresses=state['network']['addresses'],
        )
        return jsonify(
            revision=state['revision'],
            error=state['error'],
            patch_path=state['patch_path'],
            basic_exists=state['basic_exists'],
            restart=_restart_info(),
            viewer=viewer,
            items=state['items'],
            schema=state['schema'],
            warnings=state['warnings'],
            has_sensitive_fields=state['has_sensitive_fields'],
            network=state['network'],
            server_previews=state['server_previews'],
            restart_redirect=restart_redirect,
        )

    @app.put('/api/settings')
    def settings_put():
        auth_error = _check_auth_revision(host)
        if auth_error is not None:
            return auth_error
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not isinstance(body.get('revision'), str):
            raise ValueError(L10NAPI.t('Read settings and revision before saving'))
        changes = body.get('changes', {})
        reset = body.get('reset', [])
        if not isinstance(changes, dict):
            raise ValueError(L10NAPI.t('Field [{0}] must be a JSON object', 'changes'))
        if not isinstance(reset, list) or not all(isinstance(item, str) for item in reset):
            raise ValueError(L10NAPI.t('Field [{0}] must be a list of strings', 'reset'))
        confirm_non_loopback = _parse_confirm_flag(body, 'confirm_non_loopback')
        confirm_warnings = _parse_confirm_flag(body, 'confirm_warnings')
        confirm_dangerous = _parse_confirm_flag(body, 'confirm_dangerous')
        confirm_remote_lockout = _parse_confirm_flag(body, 'confirm_remote_lockout')

        basic_path, patch_path = _paths(host)
        viewer = _viewer_info(host)
        viewer_host, _viewer_port, _viewer_scheme = _viewer_endpoint()
        gate = _make_confirm_gate(
            viewer_host=viewer_host,
            confirm_warnings=confirm_warnings,
            confirm_dangerous=confirm_dangerous,
            confirm_remote_lockout=confirm_remote_lockout,
            confirm_non_loopback=confirm_non_loopback,
            proxied=viewer['proxied'],
            peer_host=viewer['peer_host'],
        )
        with host.lock:
            auth_error = _check_auth_revision(host)
            if auth_error is not None:
                return auth_error
            try:
                bootSettingsAPI.save_form_changes(
                    revision=body['revision'],
                    changes=changes,
                    reset=reset,
                    basic_conf_path=basic_path,
                    patch_conf_path=patch_path,
                    root_path=host.root,
                    confirm_gate=gate,
                )
            except bootSettingsAPI.SettingsConflictError as error:
                return jsonify(error=str(error), code=error.code), 409
            except bootSettingsAPI.SettingsValidationError as error:
                return _validation_error_response(error)
            except bootSettingsAPI.SettingsConfirmRequiredError as error:
                return _confirm_error_response(error)
            except OSError as error:
                return jsonify(error=str(error)), 500

        state = bootSettingsAPI.read_settings_state(
            basic_conf_path=basic_path,
            patch_conf_path=patch_path,
            root_path=host.root,
            runtime_webui=host.config,
            runtime_boot_config=host.boot_config,
            runtime_webui_configured_port=getattr(host, 'configured_port', None),
            runtime_startup_boot_config=getattr(host, 'startup_boot_config', None),
        )
        pending = _pending_count(state['items'])
        restart_redirect = _build_restart_redirect(
            host,
            viewer,
            state['merged_config'],
            network_addresses=state['network']['addresses'],
        )
        return jsonify(
            revision=state['revision'],
            items=state['items'],
            warnings=state['warnings'],
            has_sensitive_fields=state['has_sensitive_fields'],
            server_previews=state['server_previews'],
            restart_required=pending > 0,
            pending_count=pending,
            restart_redirect=restart_redirect,
        )

    @app.get('/api/settings/public-ip')
    def settings_public_ip_get():
        return jsonify(bootSettingsAPI.detect_public_ip())

    @app.get('/api/settings/raw')
    def settings_raw_get():
        basic_path, patch_path = _paths(host)
        return jsonify(bootSettingsAPI.read_raw_state(
            basic_conf_path=basic_path,
            patch_conf_path=patch_path,
            root_path=host.root,
        ))

    @app.post('/api/settings/raw/validate')
    def settings_raw_validate():
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not isinstance(body.get('text'), str):
            raise ValueError(L10NAPI.t('Raw JSON text must be a string'))
        basic_path, patch_path = _paths(host)
        return jsonify(bootSettingsAPI.validate_raw_text(
            body['text'],
            basic_conf_path=basic_path,
            patch_conf_path=patch_path,
            root_path=host.root,
        ))

    @app.put('/api/settings/raw')
    def settings_raw_put():
        auth_error = _check_auth_revision(host)
        if auth_error is not None:
            return auth_error
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not isinstance(body.get('revision'), str):
            raise ValueError(L10NAPI.t('Read settings and revision before saving'))
        if not isinstance(body.get('text'), str):
            raise ValueError(L10NAPI.t('Raw JSON text must be a string'))
        confirm_warnings = _parse_confirm_flag(body, 'confirm_warnings')
        confirm_dangerous = _parse_confirm_flag(body, 'confirm_dangerous')
        confirm_remote_lockout = _parse_confirm_flag(body, 'confirm_remote_lockout')

        basic_path, patch_path = _paths(host)
        viewer = _viewer_info(host)
        viewer_host, _viewer_port, _viewer_scheme = _viewer_endpoint()
        gate = _make_confirm_gate(
            viewer_host=viewer_host,
            confirm_warnings=confirm_warnings,
            confirm_dangerous=confirm_dangerous,
            confirm_remote_lockout=confirm_remote_lockout,
            proxied=viewer['proxied'],
            peer_host=viewer['peer_host'],
        )
        with host.lock:
            auth_error = _check_auth_revision(host)
            if auth_error is not None:
                return auth_error
            try:
                bootSettingsAPI.save_raw_text(
                    text=body['text'],
                    revision=body['revision'],
                    basic_conf_path=basic_path,
                    patch_conf_path=patch_path,
                    root_path=host.root,
                    confirm_gate=gate,
                )
            except bootSettingsAPI.SettingsConflictError as error:
                return jsonify(error=str(error), code=error.code), 409
            except bootSettingsAPI.SettingsValidationError as error:
                return _validation_error_response(error)
            except bootSettingsAPI.SettingsConfirmRequiredError as error:
                return _confirm_error_response(error)
            except OSError as error:
                return jsonify(error=str(error)), 500

        state = bootSettingsAPI.read_settings_state(
            basic_conf_path=basic_path,
            patch_conf_path=patch_path,
            root_path=host.root,
            runtime_webui=host.config,
            runtime_boot_config=host.boot_config,
            runtime_webui_configured_port=getattr(host, 'configured_port', None),
            runtime_startup_boot_config=getattr(host, 'startup_boot_config', None),
        )
        pending = _pending_count(state['items'])
        restart_redirect = _build_restart_redirect(
            host,
            viewer,
            state['merged_config'],
            network_addresses=state['network']['addresses'],
        )
        return jsonify(
            revision=state['revision'],
            warnings=state['warnings'],
            has_sensitive_fields=state['has_sensitive_fields'],
            server_previews=state['server_previews'],
            restart_required=pending > 0,
            pending_count=pending,
            restart_redirect=restart_redirect,
        )
