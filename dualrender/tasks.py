import queue
import threading

def background(root, action, callback):
    results = queue.SimpleQueue()
    def work():
        try:
            results.put((action(),None))
        except Exception as exc:
            results.put((None,exc))
    def poll():
        try:
            value,err = results.get_nowait()
        except queue.Empty:
            root.after(100,poll)
        else:
            callback(value,err)
    threading.Thread(target=work,daemon=True).start()
    root.after(100,poll)

