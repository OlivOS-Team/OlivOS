# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/core/web/wsgiBridgeAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   用 aiohttp 监听并桥接 WSGI（Flask）应用的轻量服务器，替代 gevent.pywsgi
'''

import asyncio
import os
import ssl
import tempfile
import threading
import traceback

from aiohttp import web
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Response

modelName = 'wsgiBridgeAPI'


async def dispatch_request(application, request, body, length, extra_environ=None):
    """把 aiohttp 请求交给 WSGI 应用（Flask 等）执行并返回 aiohttp 响应。"""
    builder = EnvironBuilder(
        path=request.path,
        base_url=f'{request.scheme}://{request.host}',
        query_string=request.query_string,
        method=request.method,
        headers=list(request.headers.items()),
        input_stream=body,
        content_length=length,
        environ_base={'REMOTE_ADDR': request.remote or ''},
    )
    try:
        environ = builder.get_environ()
    finally:
        builder.close()
    # aiohttp 已移除传输分块；WSGI 必须使用重新计算的 Content-Length。
    environ.pop('HTTP_TRANSFER_ENCODING', None)
    if extra_environ:
        environ.update(extra_environ)
    response = await asyncio.get_running_loop().run_in_executor(
        None, lambda: Response.from_app(application, environ, buffered=True))
    try:
        return web.Response(
            status=response.status_code,
            headers=list(response.headers.items()),
            body=response.get_data(),
        )
    finally:
        response.close()


class WSGIServer(object):
    """用 aiohttp 监听端口并把请求桥接给 WSGI 应用。

    生命周期与 gevent.pywsgi.WSGIServer 对齐：start() 同步完成绑定（失败直接抛异常），
    serve_forever() 阻塞运行事件循环，stop() 可从其它线程调用并等待清理。
    """

    def __init__(self, listener, application, log=None, environ=None,
                 ssl_context=None, certfile=None, keyfile=None):
        if (
            isinstance(listener, (tuple, list))
            and len(listener) == 2
            and not isinstance(listener[0], (tuple, list))
        ):
            self._listener = (listener[0], int(listener[1]))
        else:
            raise ValueError('WSGIServer listener must be a (host, port) tuple')
        self._application = application
        self._log = log
        self._environ = dict(environ or {})
        self._ssl_context = ssl_context
        self._certfile = certfile
        self._keyfile = keyfile
        self._lock = threading.Lock()
        self._closed_event = threading.Event()
        self._loop = None
        self._runner = None
        self._bound_port = None
        self._loop_thread_ident = None
        self._started = False
        self._serving = False
        self._closed = False
        self._stop_requested = False

    def _create_loop(self):
        if os.name == 'nt':
            # 与 WebUI 一致：避开 Proactor 在客户端断连时的 shutdown 异常。
            return asyncio.SelectorEventLoop()
        return asyncio.new_event_loop()

    async def _startup(self):
        # 旧 gevent 服务对请求体没有大小上限，这里保持兼容（0 表示不限制）。
        app = web.Application(client_max_size=0)
        app.router.add_route('*', '/{path:.*}', self._handle)
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=1.0)
        await runner.setup()
        self._runner = runner
        ssl_context = self._ssl_context
        if ssl_context is None and self._certfile is not None:
            ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ssl_context.load_cert_chain(certfile=self._certfile, keyfile=self._keyfile)
        site = web.TCPSite(runner, self._listener[0], self._listener[1], ssl_context=ssl_context)
        try:
            await site.start()
        except Exception:
            if site in runner.sites:
                try:
                    await site.stop()
                except Exception:
                    traceback.print_exc()
            raise
        try:
            addresses = runner.addresses
            self._bound_port = addresses[0][1] if addresses else self._listener[1]
        except Exception:
            self._bound_port = self._listener[1]

    async def _cleanup_runner(self):
        runner = self._runner
        self._runner = None
        if runner is not None:
            try:
                await runner.cleanup()
            except Exception:
                traceback.print_exc()

    async def _shutdown_on_loop(self):
        try:
            await self._cleanup_runner()
        finally:
            asyncio.get_running_loop().stop()

    async def _handle(self, request):
        buffer = tempfile.SpooledTemporaryFile(max_size=1024 * 1024)
        with buffer as body:
            length = 0
            async for chunk in request.content.iter_chunked(64 * 1024):
                body.write(chunk)
                length += len(chunk)
            body.seek(0)
            extra_environ = dict(self._environ)
            if 'SERVER_PORT' not in extra_environ and self._bound_port is not None:
                extra_environ['SERVER_PORT'] = str(self._bound_port)
            return await dispatch_request(
                self._application, request, body, length, extra_environ=extra_environ)

    def start(self):
        with self._lock:
            if self._started:
                raise RuntimeError('WSGIServer is already started')
            if self._closed:
                raise RuntimeError('WSGIServer is already closed')
            loop = self._create_loop()
            self._loop = loop
            self._loop_thread_ident = threading.get_ident()
        try:
            loop.run_until_complete(self._startup())
        except BaseException:
            try:
                if not loop.is_closed():
                    if self._runner is not None:
                        loop.run_until_complete(self._cleanup_runner())
                    loop.close()
            except Exception:
                traceback.print_exc()
            with self._lock:
                self._loop = None
                self._loop_thread_ident = None
                self._closed = True
            self._closed_event.set()
            raise
        with self._lock:
            self._started = True
            self._loop_thread_ident = None

    def serve_forever(self):
        with self._lock:
            loop = self._loop
            if loop is None or self._closed:
                return
            self._loop_thread_ident = threading.get_ident()
            self._serving = True
        try:
            loop.run_forever()
        finally:
            self._finalize_loop(loop)

    def _finalize_loop(self, loop):
        with self._lock:
            if self._loop is loop:
                self._loop = None
            self._loop_thread_ident = None
            self._serving = False
            self._started = False
            self._closed = True
        try:
            if not loop.is_closed():
                if self._runner is not None:
                    loop.run_until_complete(self._cleanup_runner())
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.run_until_complete(loop.shutdown_asyncgens())
        except BaseException as error:
            # StoppableThread 可能随时注入 SystemExit，此时仍必须把事件循环收尾关闭。
            if not isinstance(error, SystemExit):
                traceback.print_exc()
        finally:
            try:
                if not loop.is_closed():
                    loop.close()
            except BaseException as error:
                if not isinstance(error, SystemExit):
                    traceback.print_exc()
            finally:
                self._closed_event.set()

    def stop(self):
        with self._lock:
            self._stop_requested = True
            loop = self._loop
            if loop is None or self._closed:
                return
            thread_ident = self._loop_thread_ident
            serving = self._serving
        if loop.is_running() or serving:
            if thread_ident is not None and thread_ident == threading.get_ident():
                loop.create_task(self._shutdown_on_loop())
                return
            try:
                future = asyncio.run_coroutine_threadsafe(self._shutdown_on_loop(), loop)
                future.result(timeout=3.0)
            except Exception:
                traceback.print_exc()
                try:
                    loop.call_soon_threadsafe(loop.stop)
                except Exception:
                    pass
            # 等运行线程完成循环关闭再返回，避免 StoppableThread 紧接着注入 SystemExit
            # 把 loop.close() 打断，留下未关闭的事件循环与自管道。
            self._closed_event.wait(timeout=3.0)
            return
        with self._lock:
            if self._loop is not loop or self._closed:
                return
            self._loop = None
            self._loop_thread_ident = None
            self._started = False
            self._closed = True
        try:
            if not loop.is_closed():
                if self._runner is not None:
                    loop.run_until_complete(self._cleanup_runner())
                loop.close()
        except BaseException as error:
            if not isinstance(error, SystemExit):
                traceback.print_exc()
        finally:
            self._closed_event.set()
