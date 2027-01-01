/* Starts Negi Box with the Python that ships in the folder next to this exe. */
#include <windows.h>
#include <wchar.h>

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR args, int show)
{
    static wchar_t dir[MAX_PATH], exe[MAX_PATH + 32], cmd[2 * MAX_PATH + 64];
    STARTUPINFOW si = { sizeof si };
    PROCESS_INFORMATION pi;

    DWORD len = GetModuleFileNameW(NULL, dir, MAX_PATH);
    if (len == 0 || len >= MAX_PATH) {
        MessageBoxW(NULL, L"The folder path is too long. Move Negi Box somewhere shorter.", L"Negi Box", MB_OK);
        return 1;
    }
    *wcsrchr(dir, L'\\') = 0;
    swprintf(exe, MAX_PATH + 32, L"%ls\\python\\pythonw.exe", dir);
    swprintf(cmd, 2 * MAX_PATH + 64, L"\"%ls\" -I -B \"%ls\\app\\negibox.py\"", exe, dir);

    if (!CreateProcessW(exe, cmd, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
        MessageBoxW(NULL, L"Files are missing. Unzip the whole Negi Box folder first, then open Negi Box.exe.", L"Negi Box", MB_OK);
        return 1;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
