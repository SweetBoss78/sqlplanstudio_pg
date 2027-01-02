"""Bounded, cancellable CLI processes; no shell command string construction."""
from contextlib import contextmanager
import ctypes
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time


class CLIProcessError(ValueError):
    pass


def resolve_cli(tool, configured=''):
    if tool == 'openrouter':tool = 'claude'
    if tool not in ('codex', 'claude'):
        raise CLIProcessError('launcher')
    if configured:
        path = Path(configured).expanduser()
        resolved = str(path.resolve()) if path.is_file() else shutil.which(configured)
        if not resolved:raise CLIProcessError('not_found')
    else:
        resolved = shutil.which(tool)
        home = Path.home()
        folders = [home/'.local/bin',
                   Path(os.environ.get('APPDATA', home/'AppData/Roaming'))/'npm',
                   Path(os.environ.get('LOCALAPPDATA', home/'AppData/Local'))/'Programs/OpenAI/Codex/bin']
        if not resolved:
            for folder in folders:
                for name in (tool+'.exe', tool+'.cmd', tool):
                    if (folder/name).is_file():
                        resolved = str(folder/name)
                        break
                if resolved:break
        if not resolved:raise CLIProcessError('not_found')
    path = Path(resolved).resolve()
    if os.name == 'nt' and path.suffix.lower() in ('.cmd', '.bat'):
        # Official npm wrappers can be launched through node without cmd.exe.
        package = '@openai/codex/bin/codex.js' if tool == 'codex' else '@anthropic-ai/claude-code/cli.js'
        entry = path.parent/'node_modules'/package
        node = path.parent/'node.exe'
        runtime = str(node) if node.is_file() else shutil.which('node.exe')
        if not entry.is_file() or not runtime:raise CLIProcessError('launcher')
        return str(path), [runtime, str(entry)]
    if os.name == 'nt' and path.suffix.lower() == '.ps1':
        runtime = shutil.which('pwsh.exe') or shutil.which('powershell.exe')
        if not runtime:raise CLIProcessError('launcher')
        return str(path), [runtime, '-NoLogo', '-NoProfile', '-NonInteractive', '-File', str(path)]
    if os.name == 'nt' and path.suffix.lower() != '.exe':raise CLIProcessError('launcher')
    return str(path), [str(path)]


class _ProcessJob:
    """Own only this short-lived process tree, never the user's open agents."""
    def __init__(self, process):
        from ctypes import wintypes as w
        class Basic(ctypes.Structure):
            _fields_ = [('user', ctypes.c_longlong), ('job_user', ctypes.c_longlong),
                        ('flags', w.DWORD), ('min_ws', ctypes.c_size_t), ('max_ws', ctypes.c_size_t),
                        ('active', w.DWORD), ('affinity', ctypes.c_size_t), ('priority', w.DWORD), ('scheduling', w.DWORD)]
        class Extended(ctypes.Structure):
            _fields_ = [('basic', Basic), ('io', ctypes.c_ulonglong*6),
                        ('process_memory', ctypes.c_size_t), ('job_memory', ctypes.c_size_t),
                        ('peak_process', ctypes.c_size_t), ('peak_job', ctypes.c_size_t)]
        self.api = ctypes.WinDLL('kernel32', use_last_error=True)
        for name, args, result in (
            ('CreateJobObjectW', [w.LPVOID, w.LPCWSTR], w.HANDLE),
            ('SetInformationJobObject', [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD], w.BOOL),
            ('AssignProcessToJobObject', [w.HANDLE, w.HANDLE], w.BOOL),
            ('CloseHandle', [w.HANDLE], w.BOOL)):
            function = getattr(self.api, name)
            function.argtypes, function.restype = args, result
        self.handle = self.api.CreateJobObjectW(None, None)
        if not self.handle:raise OSError('job')
        limits = Extended()
        limits.basic.flags = 0x2000  # KILL_ON_JOB_CLOSE
        if (not self.api.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits))
                or not self.api.AssignProcessToJobObject(self.handle, int(process._handle))):
            self.close()
            raise OSError('job')

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


@contextmanager
def cli_folder(prefix):
    """Temporary folder for one CLI run; a stopped CLI may hold its files a moment longer."""
    folder = tempfile.mkdtemp(prefix=prefix)
    try:
        yield folder
    finally:
        deadline = time.monotonic()+5
        while os.path.isdir(folder):
            shutil.rmtree(folder, ignore_errors=True)
            if time.monotonic()>=deadline:break
            time.sleep(.05)


def run_cli(argv, *, cwd, cancellation, timeout=20, input_text='', max_bytes=1024*1024,
            environment=None):
    if cancellation.is_set():raise CLIProcessError('cancelled')
    # Inherit CLI authentication. Only an OpenRouter profile passes its own address and key.
    changes = {'NO_COLOR': '1', 'CI': '1', **(environment or {})}
    environment = {**os.environ, **changes}
    for name in [name for name, value in changes.items() if value is None]:del environment[name]
    with cli_folder('sqlstudio-cli-output-') as temporary:
        out_path, err_path = Path(temporary)/'stdout', Path(temporary)/'stderr'
        in_path = Path(temporary)/'stdin'
        in_path.write_bytes(input_text.encode('utf-8'))
        process = job = None
        try:
            # A file avoids blocking the worker on a large stdin pipe write,
            # so cancellation and deadlines remain observable while CLI starts.
            with in_path.open('rb') as input_stream, out_path.open('wb') as output, err_path.open('wb') as errors:
                process = subprocess.Popen(argv, cwd=cwd, env=environment, stdin=input_stream,
                    stdout=output, stderr=errors, shell=False,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
                    start_new_session=os.name != 'nt')
                if os.name == 'nt' and process.poll() is None:job = _ProcessJob(process)
                deadline = time.monotonic()+timeout
                while process.poll() is None:
                    if cancellation.is_set():raise CLIProcessError('cancelled')
                    if time.monotonic()>=deadline:raise CLIProcessError('timeout')
                    if out_path.stat().st_size+err_path.stat().st_size>max_bytes:
                        raise CLIProcessError('output_limit')
                    cancellation.wait(.05)
                return_code = process.returncode
                if cancellation.is_set():raise CLIProcessError('cancelled')
            if job:job.close()
            if out_path.stat().st_size+err_path.stat().st_size>max_bytes:
                raise CLIProcessError('output_limit')
            return (return_code, out_path.read_bytes().decode('utf-8', errors='replace'),
                    err_path.read_bytes().decode('utf-8', errors='replace'))
        except CLIProcessError:
            raise
        except OSError as error:
            raise CLIProcessError('launch_failed') from error
        finally:
            if job:job.close()
            if process is not None:
                if os.name != 'nt':
                    try:os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:pass
                if process.poll() is None:
                    process.kill()
                process.wait()
