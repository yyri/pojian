//go:build !windows

package companion

import (
	"os/exec"
	"syscall"
)

// spawnDetached 以脱离会话方式启动（Setsid），不随父进程退出。
func spawnDetached(py, dir, script string, args ...string) {
	cmd := exec.Command(py, append([]string{script}, args...)...)
	cmd.Dir = dir
	cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
	_ = cmd.Start()
	if cmd.Process != nil {
		_ = cmd.Process.Release()
	}
}