// Package companion 在破茧启动时拉起伴生 Python 服务（公众号时间线服务、engineConfig 守护）。
// 通过本地端口探测判断是否已在运行，未运行则以脱离进程方式启动（不随破茧退出而结束）。
package companion

import (
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"time"

	"github.com/rs/zerolog"
)

const (
	timelinePort = 2024 // 时间线服务端口
	guardPort    = 2025 // 守护单实例锁端口
)

// Start 确保伴生服务在运行。Python 或脚本缺失时仅告警，不影响破茧主功能。
func Start(logger *zerolog.Logger) {
	if logger == nil {
		nop := zerolog.Nop()
		logger = &nop
	}
	exe, err := os.Executable()
	if err != nil {
		return
	}
	dir := filepath.Dir(exe)
	py := findPython()
	if py == "" {
		logger.Warn().Msg("companion: 未找到 Python，跳过伴生服务（时间线/守护）")
		return
	}
	if !portOpen(timelinePort) {
		if fileExists(filepath.Join(dir, "_pojian_timeline_server.py")) {
			spawnDetached(py, dir, "_pojian_timeline_server.py", "--port", "2024", "--interval", "1800")
			logger.Info().Msg("companion: 已启动公众号时间线服务 (localhost:2024)")
		}
	}
	if !portOpen(guardPort) {
		if fileExists(filepath.Join(dir, "_pojian_engine_guard.py")) {
			spawnDetached(py, dir, "_pojian_engine_guard.py")
			logger.Info().Msg("companion: 已启动 engineConfig 守护")
		}
	}
}

func portOpen(port int) bool {
	c, err := net.DialTimeout("tcp", fmt.Sprintf("127.0.0.1:%d", port), 500*time.Millisecond)
	if err != nil {
		return false
	}
	_ = c.Close()
	return true
}

func fileExists(p string) bool {
	_, err := os.Stat(p)
	return err == nil
}

func findPython() string {
	for _, name := range []string{"pythonw.exe", "python.exe", "python3"} {
		if p, err := exec.LookPath(name); err == nil {
			return p
		}
	}
	for _, p := range []string{
		`D:\apps\Python313\pythonw.exe`,
		`C:\Python313\pythonw.exe`,
		`C:\Python311\pythonw.exe`,
	} {
		if fileExists(p) {
			return p
		}
	}
	return ""
}