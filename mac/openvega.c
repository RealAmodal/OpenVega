/* OpenVega.app/Contents/MacOS/OpenVega: starts the Python inside the app, in this same program, so that macOS shows OpenVega in the Dock and asks for permission in its
 * name. Without words it opens the window. With words it is python itself, for the parts that run beside it.
 *
 * It is built without Apple's headers, so that any computer with clang and lld can build it: see packaging/build.py. libsystem.tbd names the few functions it uses. */
typedef unsigned int uint32;
extern int _NSGetExecutablePath(char *path, uint32 *size);
extern char *realpath(const char *path, char *whole);
extern char *strrchr(const char *text, int letter);
extern int snprintf(char *to, unsigned long size, const char *shape, ...);
extern int setenv(const char *name, const char *value, int again);
extern void *dlopen(const char *path, int how);
extern void *dlsym(void *library, const char *name);
extern char *dlerror(void);
extern int puts(const char *text);

#define ROOM 1024

int main(int count, char **words) {
    static char path[ROOM], own[ROOM], whole[ROOM], to[ROOM + 64];
    static char *start[] = {0, "-m", "openvega", 0};
    uint32 size = ROOM;
    char *last;
    if (_NSGetExecutablePath(path, &size) || !realpath(path, own) || !realpath(path, whole)) return 1;
    for (int up = 0; up < 2; up++) { /* from Contents/MacOS/OpenVega to Contents */
        if (!(last = strrchr(whole, '/'))) return 1;
        *last = 0;
    }
    snprintf(to, sizeof to, "%s/Resources/python", whole);
    setenv("PYTHONHOME", to, 1);
    snprintf(to, sizeof to, "%s/Resources", whole);
    setenv("PYTHONPATH", to, 1);
    setenv("PYTHONUTF8", "1", 1);
    setenv("PYTHONDONTWRITEBYTECODE", "1", 1); /* a changed app would no longer match its signature */
    setenv("PYTHONNOUSERSITE", "1", 1);
    setenv("SSL_CERT_FILE", "/etc/ssl/cert.pem", 0); /* macOS's own list */
    snprintf(to, sizeof to, "%s/Resources/python/lib/lib" PYTHON_LIBRARY ".dylib", whole);
    void *python = dlopen(to, 2 | 8); /* RTLD_NOW, RTLD_GLOBAL */
    int (*run)(int, char **) = python ? (int (*)(int, char **))dlsym(python, "Py_BytesMain") : 0;
    if (!run) {
        puts(dlerror());
        return 1;
    }
    start[0] = words[0] = own; /* what Python calls sys.executable */
    return count > 1 ? run(count, words) : run(3, start);
}
