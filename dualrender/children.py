"""Own only render and probe processes launched by this client."""
import os
import subprocess
import threading
import uuid

if os.name=='nt':
    import win32job, pywintypes

class Child(subprocess.Popen):
    def __init__(self,*args,**kwargs):
        self._guard=None
        self._guard_lock=threading.Lock()
        if os.name=='nt':
            handle=win32job.CreateJobObject(None,'DualRender-'+uuid.uuid4().hex)
            info=win32job.QueryInformationJobObject(handle,win32job.JobObjectExtendedLimitInformation)
            info['BasicLimitInformation']['LimitFlags'] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(handle,win32job.JobObjectExtendedLimitInformation,info)
        super().__init__(*args,**kwargs)
        if os.name=='nt':
            try:
                win32job.AssignProcessToJobObject(handle,int(self._handle))
            except pywintypes.error:
                if self.poll() is None:
                    self.kill()
                    self.wait()
                    raise
            else:
                self._guard=handle

    def release(self):
        # Windows also closes this private, non-inherited handle if the UI dies.
        with self._guard_lock:
            guard,self._guard=self._guard,None
            if guard is not None:
                guard.Close()

    def interrupt(self):
        self.release()
        if self.poll() is None:
            self.terminate()
        try:
            self.wait(timeout=8)
        except subprocess.TimeoutExpired:
            if self.poll() is None:
                self.kill()
                self.wait(timeout=5)

    def __exit__(self,*args):
        self.release()
        return super().__exit__(*args)

def run(*args,timeout=None,capture_output=False,**kwargs):
    if capture_output:
        kwargs.update(stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    with Child(*args,**kwargs) as process:
        try:
            out,err=process.communicate(timeout=timeout)
        except BaseException:
            process.interrupt()
            process.wait()
            raise
        return subprocess.CompletedProcess(process.args,process.returncode,out,err)


