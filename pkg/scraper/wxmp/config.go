package wxmp

// WebsocketPath is the API route used by the official-account page client.
const WebsocketPath = "/ws/mp"

type OfficialAccountConfig struct {
	RootDir                   string   `json:"rootDir"`
	WorkDir                   string   `json:"workDir"`
	Enabled                   bool     `json:"officialAccountEnabled"`
	OpenInSystemBrowser       bool     `json:"openInSystemBrowser"`     // 公众号文章自动用系统浏览器打开
	CloseWeChatView           bool     `json:"closeWeChatView"`         // 文章不在微信内置浏览器打开，直接转系统浏览器并自动关闭微信页面
	TimelineUrl               string   `json:"timelineUrl"`             // 设置后点开文章改为打开此时间线URL(附?biz=)，如 http://localhost:2024
	DebugShowError            bool     `json:"debugShowError"`
	Protocol                  string   `json:"protocol"`
	Hostname                  string   `json:"hostname"`
	Port                      int      `json:"port"`
	Addr                      string   `json:"addr"`
	RemoteServerEnabled       bool     `json:"remoteServerEnabled"`
	RemoteServerProtocol      string   `json:"remoteServerProtocol"`
	RemoteServerHostname      string   `json:"remoteServerHostname"`
	RemoteServerPort          int      `json:"remoteServerPort"`
	RefreshToken              string   `json:"officialServerRefreshToken"`
	TokenFilepath             string   `json:"tokenFilepath"`
	RefreshSkipMinutes        int      `json:"refreshSkipMinutes"`
	MaxWebsocketClients       int      `json:"maxWebsocketClients"`
	AccountIdsRefreshInterval []string `json:"accountIdsRefreshInterval"`
	GlobalScriptPath          string   `json:"-"`
	GlobalScriptURL           string   `json:"-"`
	InjectContentScript       string   `json:"injectContentScript"`
}
