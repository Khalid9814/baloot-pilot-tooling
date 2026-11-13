#!/usr/bin/env python3
"""Run a fixture command with inherited kernel socket/egress denial.

Uses libseccomp's architecture-aware syscall resolver, not handwritten BPF.
Documentation: https://man7.org/linux/man-pages/man3/seccomp_rule_add.3.html
"""
import ctypes
import errno
import os
import sys


def main():
    library=ctypes.CDLL('libseccomp.so.2',use_errno=True)
    library.seccomp_init.argtypes=[ctypes.c_uint32]
    library.seccomp_init.restype=ctypes.c_void_p
    library.seccomp_syscall_resolve_name.argtypes=[ctypes.c_char_p]
    library.seccomp_syscall_resolve_name.restype=ctypes.c_int
    library.seccomp_rule_add.argtypes=[ctypes.c_void_p,ctypes.c_uint32,ctypes.c_int,ctypes.c_uint]
    library.seccomp_load.argtypes=[ctypes.c_void_p]
    library.seccomp_release.argtypes=[ctypes.c_void_p]
    ctx=library.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW
    if not ctx:raise OSError('seccomp_init failed')
    try:
        for name in ('socket','connect','sendto','sendmsg','sendmmsg'):
            number=library.seccomp_syscall_resolve_name(name.encode())
            if number<0:raise OSError('unsupported syscall '+name)
            result=library.seccomp_rule_add(ctx,0x00050000|errno.EPERM,number,0)
            if result:raise OSError(-result,'seccomp_rule_add '+name)
        result=library.seccomp_load(ctx)
        if result:raise OSError(-result,'seccomp_load')
    finally:library.seccomp_release(ctx)
    os.execvp(sys.argv[1],sys.argv[1:])


if __name__=='__main__':main()
