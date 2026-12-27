//go:build windows

package companion

import (
	"os/exec"
	"syscall"
)

// spawnDetached 以脱离进程方式启动（DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP），不随父进程退出。
func spawnDetached(py, dir, script string, args ...string) {
	cmd := exec.Command(py, append([]string{script}, args...)...)
	cmd.Dir = dir
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: 0x00000008 | 0x00000200}
	_ = cmd.Start()
	if cmd.Process != nil {
		_ = cmd.Process.Release()
	}
}