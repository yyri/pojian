package wxmp

import (
	"encoding/json"
	"os"
	"path/filepath"
)

// RuntimeOptions 运行时开关（由设置页 GUI 写入 pojian_runtime.json，pojian 每次点文章动态读取，无需重启）。
type RuntimeOptions struct {
	OpenArticle  bool `json:"openArticle"`  // 在系统浏览器打开原文
	OpenTimeline bool `json:"openTimeline"` // 在系统浏览器打开时间线
}

// DefaultRuntimeOptions 文件缺失时的默认值（沿用既有行为：开时间线、不开原文）。
func DefaultRuntimeOptions() RuntimeOptions {
	return RuntimeOptions{OpenArticle: false, OpenTimeline: true}
}

// LoadRuntimeOptions 从 workDir/pojian_runtime.json 读取开关，缺失或损坏时回退默认。
func LoadRuntimeOptions(workDir string) RuntimeOptions {
	opts := DefaultRuntimeOptions()
	if workDir == "" {
		return opts
	}
	data, err := os.ReadFile(filepath.Join(workDir, "pojian_runtime.json"))
	if err != nil {
		return opts
	}
	var parsed RuntimeOptions
	if err := json.Unmarshal(data, &parsed); err != nil {
		return opts
	}
	return parsed
}