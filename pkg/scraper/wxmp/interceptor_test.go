package wxmp

import (
	"net/url"
	"os"
	"strings"
	"sync"
	"testing"
	"time"
)

func TestNormalizeArticleURL(t *testing.T) {
	cases := []struct {
		raw  string
		want string
	}{
		{
			"https://mp.weixin.qq.com/s?__biz=MzA3&mid=2247&idx=1&sn=abc&chksm=xyz&scene=27",
			"biz=MzA3&mid=2247&idx=1&sn=abc",
		},
		{
			"https://mp.weixin.qq.com/s/AbCdEf?foo=1",
			"/s/AbCdEf?foo=1",
		},
		{
			"https://mp.weixin.qq.com/s?__biz=MzU1Njc2NzM5Mg%3D%3D&idx=1&mid=2247485120&sn=9992a4354324e05ba44043bdbe49d69c&poc_token=HD_z_GqjPdvSJnj7jCtS2vmM7Xv4cX16BS0kOpAa",
			"biz=MzU1Njc2NzM5Mg==&mid=2247485120&idx=1&sn=9992a4354324e05ba44043bdbe49d69c",
		},
		{
			"https://mp.weixin.qq.com/s?__biz=MzU1Njc2NzM5Mg%3D%3D&idx=1&mid=2247485120&sn=9992a4354324e05ba44043bdbe49d69c&poc_token=HJTy_Gqj7040nFBDxG2GzAMiiVGqnqZoyk8lj_SA",
			"biz=MzU1Njc2NzM5Mg==&mid=2247485120&idx=1&sn=9992a4354324e05ba44043bdbe49d69c",
		},
		{
			"https://mp.weixin.qq.com/s/LCbnMZCLy5ReOCYBApR91Q",
			"/s/LCbnMZCLy5ReOCYBApR91Q?",
		},
		{
			"https://mp.weixin.qq.com/s?t=pages/image_detail&scene=1&__biz=MzYy&mid=123",
			"/s?t=pages/image_detail&scene=1&__biz=MzYy&mid=123",
		},
	}
	for _, c := range cases {
		u, err := url.Parse(c.raw)
		if err != nil {
			t.Fatal(err)
		}
		if got := normalize_article_url(u); got != c.want {
			t.Errorf("normalize_article_url(%s) = %s, want %s", c.raw, got, c.want)
		}
	}
}

func TestBuildCleanArticleURL(t *testing.T) {
	u, err := url.Parse("https://mp.weixin.qq.com/s?__biz=MzA3&mid=2247&idx=1&sn=abc&chksm=xyz&scene=27&key=token")
	if err != nil {
		t.Fatal(err)
	}
	got := build_clean_article_url(u)
	want := "https://mp.weixin.qq.com/s?__biz=MzA3&idx=1&mid=2247&sn=abc"
	if got != want {
		t.Errorf("build_clean_article_url = %s, want %s", got, want)
	}

	short, _ := url.Parse("https://mp.weixin.qq.com/s/AbCdEf")
	if got := build_clean_article_url(short); got != short.String() {
		t.Errorf("short link should stay unchanged, got %s", got)
	}
}

func TestConsumeReloadDecision(t *testing.T) {
	now := time.Now()

	// 首次见到文章：应打开
	first := &article_open_state{}
	if open, dup := first.consume_reload_decision(now); !open || dup {
		t.Errorf("first sighting should open, got open=%v dup=%v", open, dup)
	}

	// 同一次页面浏览的后续请求（无重载标记）：静默跳过
	if open, dup := first.consume_reload_decision(now.Add(time.Second)); open || dup {
		t.Errorf("ongoing traffic should be silent, got open=%v dup=%v", open, dup)
	}

	// 窗口内重新点开：跳过并标记重复
	first.reload_seen = true
	if open, dup := first.consume_reload_decision(now.Add(30 * time.Minute)); open || !dup {
		t.Errorf("re-click within window should be duplicate, got open=%v dup=%v", open, dup)
	}

	// 窗口外重新点开：再次打开
	first.reload_seen = true
	if open, dup := first.consume_reload_decision(now.Add(articleOpenDedupWindow + time.Hour)); !open || dup {
		t.Errorf("re-click after window should open again, got open=%v dup=%v", open, dup)
	}

	// 窗口边界：恰好等于窗口时长时视为已过期，重新打开
	boundary := &article_open_state{last_opened: now.Add(-articleOpenDedupWindow), reload_seen: true}
	if open, dup := boundary.consume_reload_decision(now); !open || dup {
		t.Errorf("exactly at window edge should open again, got open=%v dup=%v", open, dup)
	}

	// 窗口边界内一秒：跳过
	edge := &article_open_state{last_opened: now.Add(-articleOpenDedupWindow + time.Second), reload_seen: true}
	if open, dup := edge.consume_reload_decision(now); open || !dup {
		t.Errorf("one second inside window should be duplicate, got open=%v dup=%v", open, dup)
	}
}

func TestConsumeReloadDecisionRefererGap(t *testing.T) {
	now := time.Now()

	// 恢复自磁盘的状态（last_opened 有值、本进程未见过请求）：
	// 原生直接打开旧文章 → 首次 sighting 视为页面加载，判定为重复
	persisted := &article_open_state{last_opened: now.Add(-time.Hour)}
	if open, dup := persisted.consume_reload_decision(now); open || !dup {
		t.Errorf("restored state first sighting should be duplicate, got open=%v dup=%v", open, dup)
	}

	// 页面持续请求（间隔小于阈值）：静默
	if open, dup := persisted.consume_reload_decision(now.Add(30 * time.Second)); open || dup {
		t.Errorf("ongoing traffic within gap should be silent, got open=%v dup=%v", open, dup)
	}

	// 请求间隔超过阈值（视为重新打开页面）：再次判定为重复
	if open, dup := persisted.consume_reload_decision(now.Add(articleRefererGap + time.Minute)); open || !dup {
		t.Errorf("stale sighting should be duplicate, got open=%v dup=%v", open, dup)
	}
}

func TestDecidePageLoad(t *testing.T) {
	now := time.Now()
	s := &article_open_state{}

	// 首次加载：打开
	if open, dup := s.decide_page_load(now); !open || dup {
		t.Errorf("first page load should open, got open=%v dup=%v", open, dup)
	}
	// 窗口内再次加载：跳过并标记重复
	if open, dup := s.decide_page_load(now.Add(time.Hour)); open || !dup {
		t.Errorf("re-load within window should be duplicate, got open=%v dup=%v", open, dup)
	}
	// 窗口外再次加载：重新打开
	if open, dup := s.decide_page_load(now.Add(articleOpenDedupWindow + time.Hour)); !open || dup {
		t.Errorf("re-load after window should open, got open=%v dup=%v", open, dup)
	}
}

func TestIsArticlePageURL(t *testing.T) {
	full, _ := url.Parse("https://mp.weixin.qq.com/s?__biz=MzA3&mid=2247&idx=1&sn=abc&chksm=xyz")
	if !is_article_page_url(full) {
		t.Error("full article url should match")
	}
	image_detail, _ := url.Parse("https://mp.weixin.qq.com/s?t=pages/image_detail&scene=1&from_masonry=1&__biz=MzYy")
	if !is_article_page_url(image_detail) {
		t.Error("image detail page should match")
	}
	short, _ := url.Parse("https://mp.weixin.qq.com/s/LCbnMZCLy5ReOCYBApR91Q")
	if !is_article_page_url(short) {
		t.Error("short link should match")
	}
	feed, _ := url.Parse("https://mp.weixin.qq.com/s/index.html?data_version=8531129&from_mpxworker=1")
	if is_article_page_url(feed) {
		t.Error("feed list page should not match")
	}
	partial, _ := url.Parse("https://mp.weixin.qq.com/s?chksm=xyz&scene=27")
	if is_article_page_url(partial) {
		t.Error("url without biz should not match")
	}
	other, _ := url.Parse("https://mp.weixin.qq.com/mp/homepage")
	if is_article_page_url(other) {
		t.Error("non-article path should not match")
	}
}

func TestBuildClosePageHTML(t *testing.T) {
	opened := build_close_page_html(true, false)
	if !strings.Contains(opened, "已在系统浏览器打开") {
		t.Error("opened page should show opened title")
	}
	dup := build_close_page_html(false, true)
	if !strings.Contains(dup, "未重复打开") {
		t.Error("duplicate page should show duplicate title")
	}
	if !strings.Contains(opened, "close_now") {
		t.Error("page should contain auto close script")
	}
}

func TestArticleStatesPersistRoundTrip(t *testing.T) {
	dir := t.TempDir()
	path := dir + "/pojian_opened_articles.json"

	var states sync.Map
	states.Store("k1", &article_open_state{last_opened: time.Now().Add(-time.Hour), last_url: "https://mp.weixin.qq.com/s?__biz=k1"})
	states.Store("k2", &article_open_state{last_opened: time.Now().Add(-articleOpenDedupWindow * 2)}) // 窗口外，应被清理
	save_article_states(&states, path)

	var restored sync.Map
	load_article_states(&restored, path)
	v, ok := restored.Load("k1")
	if !ok {
		t.Fatal("k1 within window should be restored")
	}
	if v.(*article_open_state).last_url != "https://mp.weixin.qq.com/s?__biz=k1" {
		t.Errorf("k1 url should be restored, got %q", v.(*article_open_state).last_url)
	}
	if _, ok := restored.Load("k2"); ok {
		t.Error("k2 outside window should be pruned")
	}
}

func TestArticleStatesPersistLegacyFormat(t *testing.T) {
	dir := t.TempDir()
	path := dir + "/pojian_opened_articles.json"
	// 旧格式：值为纯时间戳字符串
	legacy := "{\n  \"biz=old&mid=1&idx=1&sn=x\": \"" + time.Now().Add(-time.Hour).Format(time.RFC3339) + "\"\n}"
	if err := os.WriteFile(path, []byte(legacy), 0o600); err != nil {
		t.Fatal(err)
	}
	var states sync.Map
	load_article_states(&states, path)
	v, ok := states.Load("biz=old&mid=1&idx=1&sn=x")
	if !ok {
		t.Fatal("legacy format entry should be restored")
	}
	if v.(*article_open_state).last_opened.IsZero() {
		t.Error("legacy entry timestamp should be parsed")
	}
}

func TestCaptureCredentialProbeNewKey(t *testing.T) {
	t.Chdir(t.TempDir())
	u1 := "https://mp.weixin.qq.com/s?__biz=NEWBIZ1&mid=1&idx=1&sn=a&key=KEY_ONE&pass_ticket=x"
	u2 := "https://mp.weixin.qq.com/s?__biz=NEWBIZ1&mid=2&idx=1&sn=b&key=KEY_ONE&pass_ticket=x"
	u3 := "https://mp.weixin.qq.com/s?__biz=NEWBIZ1&mid=3&idx=1&sn=c&key=KEY_TWO&pass_ticket=x"
	if !capture_credential_probe(u1, nil) {
		t.Fatal("first key should be detected as new")
	}
	if capture_credential_probe(u2, nil) {
		t.Error("same key should not be reported as new")
	}
	if !capture_credential_probe(u3, nil) {
		t.Error("changed key should be reported as new")
	}
	data, err := os.ReadFile(credential_probe_file)
	if err != nil {
		t.Fatal(err)
	}
	if lines := strings.Split(strings.TrimSpace(string(data)), "\n"); len(lines) != 3 {
		t.Errorf("probe log should have 3 lines, got %d", len(lines))
	}
}

func TestIsFullCredentialURL(t *testing.T) {
	yes, _ := url.Parse("https://channels.weixin.qq.com/web/pages/mp_profile?__biz=MzA&key=k&uin=u&pass_ticket=p")
	if !is_full_credential_url(yes) {
		t.Error("url with biz+key+uin+pass_ticket should be full credential")
	}
	no1, _ := url.Parse("https://channels.weixin.qq.com/web/pages/mp_profile?__biz=MzA&key=k")
	if is_full_credential_url(no1) {
		t.Error("url missing uin/pass_ticket should not be full credential")
	}
	no2, _ := url.Parse("https://mp.weixin.qq.com/s?__biz=MzA&mid=1&sn=x")
	if is_full_credential_url(no2) {
		t.Error("article url without key should not be full credential")
	}
}