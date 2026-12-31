# -*- encoding: utf-8 -*-
r'''
@File      :   tests/test_wsgi_bridge.py
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   aiohttp→Flask WSGI 桥接（替代 gevent.pywsgi）与虚拟终端 HTTP 服务回归测试
'''

import datetime
import json
import queue
import socket
import ssl
import threading
import time
import urllib.request
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from flask import Flask, jsonify, request

import OlivOS
from OlivOS.adapter.qqGuild import qqGuildv2WebhookServerAPI as webhook_api


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def _wait_for_port(port, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            if sock.connect_ex(('127.0.0.1', port)) == 0:
                return True
        time.sleep(0.02)
    return False


def _serve(server):
    server.start()
    server.serve_forever()


def _make_app():
    app = Flask('wsgi_bridge_test')

    @app.route('/echo/<name>', methods=['GET', 'POST'])
    def echo(name):
        return jsonify({
            'name': name,
            'query': request.args.get('q'),
            'body': request.get_data(as_text=True),
            'host': request.host,
            'server_name': request.environ.get('SERVER_NAME'),
            'server_port': request.environ.get('SERVER_PORT'),
        }), 201, {'X-Bridge': 'yes'}

    return app


def test_wsgi_bridge_serves_get_post_and_releases_port():
    port = _free_port()
    server = OlivOS.wsgiBridgeAPI.WSGIServer(('127.0.0.1', port), _make_app())
    thread = threading.Thread(target=_serve, args=(server,), daemon=True)
    thread.start()
    try:
        assert _wait_for_port(port)
        req = urllib.request.Request(
            f'http://127.0.0.1:{port}/echo/world?q=1',
            data=b'payload',
            headers={'Content-Type': 'text/plain'},
            method='POST',
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=5.0) as resp:
            assert resp.status == 201
            assert resp.headers['X-Bridge'] == 'yes'
            body = json.loads(resp.read().decode('utf-8'))
        assert body == {
            'name': 'world',
            'query': '1',
            'body': 'payload',
            'host': f'127.0.0.1:{port}',
            'server_name': '127.0.0.1',
            'server_port': str(port),
        }
    finally:
        server.stop()
        thread.join(timeout=5.0)
    assert not thread.is_alive()

    # 停服后端口必须立即释放，能被新的监听实例复用。
    replacement = OlivOS.wsgiBridgeAPI.WSGIServer(('127.0.0.1', port), _make_app())
    try:
        replacement.start()
    finally:
        replacement.stop()


def test_wsgi_bridge_raises_on_bind_failure():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.bind(('127.0.0.1', 0))
        occupied.listen(1)
        port = occupied.getsockname()[1]
        server = OlivOS.wsgiBridgeAPI.WSGIServer(('127.0.0.1', port), _make_app())
        with pytest.raises(OSError):
            server.start()
        server.stop()


def _write_self_signed_cert(directory, hostname):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)]))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(hostname)]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_path = Path(directory) / f'{hostname}.crt'
    key_path = Path(directory) / f'{hostname}.key'
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ))
    return str(cert_path), str(key_path)


def _tls_peer_common_name(port, server_hostname):
    client_context = ssl.create_default_context()
    client_context.check_hostname = False
    client_context.verify_mode = ssl.CERT_NONE
    with socket.create_connection(('127.0.0.1', port), timeout=5.0) as raw_socket:
        with client_context.wrap_socket(raw_socket, server_hostname=server_hostname) as tls_socket:
            tls_socket.sendall(
                f'GET / HTTP/1.1\r\nHost: {server_hostname}\r\nConnection: close\r\n\r\n'.encode('ascii')
            )
            response = b''
            while True:
                chunk = tls_socket.recv(4096)
                if not chunk:
                    break
                response += chunk
            der = tls_socket.getpeercert(binary_form=True)
    cert = x509.load_der_x509_certificate(der)
    subject = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    return subject[0].value, response


def test_wsgi_bridge_tls_uses_sni_certificate(tmp_path):
    pairs = [
        _write_self_signed_cert(tmp_path, 'a.example.test'),
        _write_self_signed_cert(tmp_path, 'b.example.test'),
    ]
    ssl_context, failed = webhook_api.build_qqGuildv2_webhook_ssl_context(pairs)
    assert ssl_context is not None and failed == []
    app = Flask('sni_test')
    app.add_url_rule('/', 'index', lambda: 'ok')
    port = _free_port()
    server = OlivOS.wsgiBridgeAPI.WSGIServer(
        ('127.0.0.1', port), app, ssl_context=ssl_context)
    thread = threading.Thread(target=_serve, args=(server,), daemon=True)
    thread.start()
    try:
        assert _wait_for_port(port)
        for hostname in ('a.example.test', 'b.example.test'):
            common_name, response = _tls_peer_common_name(port, hostname)
            assert common_name == hostname
            assert b'200 OK' in response and response.endswith(b'ok')
    finally:
        server.stop()
        thread.join(timeout=5.0)
    assert not thread.is_alive()


def test_virtual_terminal_postapi_http_server_returns_reply_and_stops(monkeypatch):
    port = _free_port()
    bot = OlivOS.API.bot_info_T(
        id=10001,
        host='127.0.0.1',
        port=port,
        platform_sdk='terminal_link',
        platform_platform='terminal',
        platform_model='postapi',
        server_type='post',
    )
    tx_queue = queue.Queue()
    server = OlivOS.virtualTerminalLinkServerAPI.server(
        'test-terminal-post',
        rx_queue=queue.Queue(),
        tx_queue=tx_queue,
        bot_info_dict=bot,
    )
    monkeypatch.setattr(OlivOS.virtualTerminalLinkServerAPI.uuid, 'uuid4', lambda: 'fixed-event-id')
    monkeypatch.setattr(
        OlivOS.virtualTerminalLinkServerAPI.OlivOS.pluginAPI.shallow,
        'rx_packet',
        lambda sdk_event: ('terminal-packet', sdk_event),
    )
    server.Proc_data['reply_event_pool']['fixed-event-id'] = {'reply': True}
    thread = threading.Thread(target=server.set_flask, daemon=True)
    thread.start()
    try:
        assert _wait_for_port(port)
        req = urllib.request.Request(
            f'http://127.0.0.1:{port}/',
            data=json.dumps({'type': 'ping'}).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=5.0) as resp:
            assert resp.status == 200
            assert resp.headers['Content-Type'].startswith('application/json')
            assert resp.headers['Access-Control-Allow-Origin'] == '*'
            assert json.loads(resp.read().decode('utf-8')) == {'reply': True}
        packet = tx_queue.get_nowait()
        assert packet[0] == 'terminal-packet'
        assert server.account_activity()[bot.hash] > 0
    finally:
        server.on_terminate()
        thread.join(timeout=5.0)
    assert not thread.is_alive()
    assert server._wsgi_server is None
