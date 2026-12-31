"""Regression: stop only the child created by DualRender; do not touch other processes."""
import os
import subprocess
import sys
import unittest
from dualrender import children

class OwnedProcessTests(unittest.TestCase):
    def test_interrupt_preserves_unrelated_process(self):
        cmd=[sys.executable,'-c','import time; time.sleep(60)']
        with subprocess.Popen(cmd) as unrelated:
            try:
                with children.Child(cmd) as owned:
                    self.assertIsNone(owned.poll())
                    owned.interrupt()
                    self.assertIsNotNone(owned.poll())
                    self.assertIsNone(unrelated.poll())
            finally:
                if unrelated.poll() is None:unrelated.terminate()
                unrelated.wait(timeout=10)

    @unittest.skipUnless(os.name=='nt','Windows job ownership')
    def test_exit_parent_releases_owned_child(self):
        import win32api,win32con,win32event,win32process
        # Use a handle for the known child during the test; never kill by executable name.
        code=('import sys,time;from dualrender import children;'
              'p=children.Child([sys.executable,"-c","import time;time.sleep(60)"]);'
              'print(p.pid,flush=True);time.sleep(60)')
        with subprocess.Popen([sys.executable,'-c',code],stdout=subprocess.PIPE,
                              text=True) as host:
            handle=None
            try:
                pid=int(host.stdout.readline().strip())
                handle=win32api.OpenProcess(win32con.SYNCHRONIZE|win32con.PROCESS_TERMINATE,False,pid)
                self.assertEqual(win32event.WaitForSingleObject(handle,0),win32con.WAIT_TIMEOUT)
                host.terminate();host.wait(timeout=10)
                self.assertEqual(win32event.WaitForSingleObject(handle,10000),win32con.WAIT_OBJECT_0)
            finally:
                if host.poll() is None:host.terminate();host.wait(timeout=10)
                if handle is not None:
                    if win32event.WaitForSingleObject(handle,0)==win32con.WAIT_TIMEOUT:
                        win32process.TerminateProcess(handle,1)
                    handle.Close()
