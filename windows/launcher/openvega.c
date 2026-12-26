/* OpenVega.exe: starts the Python that is in the folder "python" beside it, inside itself. So Windows shows OpenVega, with its own icon, in the taskbar, in Task
 * Manager and in the firewall, and not some python.exe. Without words it opens the window. With words it is python itself, for the parts that run beside it.
 *
 * x86_64-w64-mingw32-windres openvega.rc -O coff -o openvega.res
 * x86_64-w64-mingw32-gcc -municode -mwindows -O2 -s -o OpenVega.exe openvega.c openvega.res */
#include <windows.h>
#include <wchar.h>

typedef int (*py_main)(int, wchar_t **);

static int stop(const wchar_t *why) {
    MessageBoxW(NULL, why, L"OpenVega", MB_ICONERROR);
    return 1;
}

int wmain(int count, wchar_t **words) {
    static wchar_t here[4096], path[4200];
    static wchar_t *start[] = {NULL, L"-m", L"openvega", NULL};
    DWORD size = GetModuleFileNameW(NULL, here, 4096);
    wchar_t *last = wcsrchr(here, L'\\');
    if (!size || size >= 4096 || !last) return stop(L"OpenVega could not find its own folder.");
    start[0] = words[0];
    *last = 0;
    swprintf(path, 4200, L"%ls\\python", here);
    SetEnvironmentVariableW(L"PYTHONHOME", path);
    SetEnvironmentVariableW(L"PYTHONPATH", here);
    SetEnvironmentVariableW(L"PYTHONUTF8", L"1");           /* text files are UTF-8 on every system */
    SetEnvironmentVariableW(L"PYTHONDONTWRITEBYTECODE", L"1");
    SetEnvironmentVariableW(L"PYTHONNOUSERSITE", L"1");     /* nothing from another Python on this PC */
    SetDllDirectoryW(path);
    swprintf(path, 4200, L"%ls\\python\\" PYTHON_DLL, here);
    HMODULE python = LoadLibraryExW(path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (!python) return stop(L"OpenVega is not complete. Unzip all of it, then start it again.");
    py_main run = (py_main)(void *)GetProcAddress(python, "Py_Main");
    if (!run) return stop(L"OpenVega is not complete. Download it again.");
    return count > 1 ? run(count, words) : run(3, start);
}
