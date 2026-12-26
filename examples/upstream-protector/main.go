// upstream-protector gates a single HTTP origin with AnyAuth device approvals.
package main

import (
	"bufio"
	"bytes"
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"os/signal"
	"path/filepath"
	"reflect"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/golang-jwt/jwt/v5"
	"golang.org/x/term"
)

const action = "session.login"
const prefix = "/_cgi_auth"

var methods = map[string]string{"confirm": "approval", "password": "password", "bio": "biometric"}
var uuid = regexp.MustCompile("^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$")
var codePattern = regexp.MustCompile("^[0-9]{6}$")
var invalid = errors.New("invalid AnyAuth response or signature binding")

type config struct {
	API, ClientID, Token, CA, Issuer, SubjectID, Level string
	Keys                                               map[string]string
	Site, Upstream                                     string
	Port, TTL                                          int
}

func origin(raw string, local bool) (*url.URL, error) {
	u, err := url.Parse(raw)
	if err != nil || u.Hostname() == "" || u.User != nil || u.Path != "" || u.RawQuery != "" || u.ForceQuery || u.Fragment != "" ||
		(u.Scheme != "https" && !(local && u.Scheme == "http" && slices.Contains([]string{"127.0.0.1", "localhost", "::1"}, u.Hostname()))) {
		return nil, errors.New("expected HTTPS origin without trailing slash (loopback HTTP allowed for site/upstream)")
	}
	return u, nil
}

func digest(s string) string {
	h := sha256.Sum256([]byte(s))
	return base64.RawURLEncoding.EncodeToString(h[:])
}
func random() string {
	b := make([]byte, 32)
	rand.Read(b)
	return base64.RawURLEncoding.EncodeToString(b)
}

type apiClient struct {
	config
	http *http.Client
	keys map[string]*ecdsa.PublicKey
}

func connect(c config) (*apiClient, error) {
	if _, err := origin(c.API, false); err != nil {
		return nil, err
	}
	if !uuid.MatchString(c.ClientID) || c.Token == "" {
		return nil, errors.New("client ID and token required")
	}
	tr := http.DefaultTransport.(*http.Transport).Clone()
	tr.Proxy = nil
	if c.CA != "" {
		data, err := os.ReadFile(c.CA)
		if err != nil {
			return nil, err
		}
		roots := x509.NewCertPool()
		if !roots.AppendCertsFromPEM(data) {
			return nil, errors.New("invalid CA")
		}
		tr.TLSClientConfig = &tls.Config{RootCAs: roots, MinVersion: tls.VersionTLS12}
	}
	return &apiClient{config: c, http: &http.Client{Timeout: 10 * time.Second, Transport: tr, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}, nil
}

func (a *apiClient) validate() error {
	if _, err := origin(a.Site, true); err != nil {
		return err
	}
	if _, err := origin(a.Upstream, true); err != nil {
		return err
	}
	if a.Port < 1 || a.Port > 65535 || a.TTL < 1 || a.TTL > 86400 || !uuid.MatchString(a.SubjectID) || methods[a.Level] == "" || len(a.Keys) == 0 || a.Issuer == "" {
		return errors.New("invalid config, port or TTL (1–86400 seconds)")
	}
	a.keys = make(map[string]*ecdsa.PublicKey)
	for kid, pem := range a.Keys {
		key, err := jwt.ParseECPublicKeyFromPEM([]byte(pem))
		if err != nil || key.Curve != elliptic.P256() {
			return invalid
		}
		der, err := x509.MarshalPKIXPublicKey(key)
		if err != nil || digest(string(der)) != kid {
			return invalid
		}
		a.keys[kid] = key
	}
	return nil
}

func (a *apiClient) call(ctx context.Context, path string, body, out any) error {
	method := http.MethodGet
	var reader io.Reader
	if body != nil {
		method = http.MethodPost
		b, err := json.Marshal(body)
		if err != nil {
			return err
		}
		reader = bytes.NewReader(b)
	}
	req, err := http.NewRequestWithContext(ctx, method, a.API+"/api/v1/"+path, reader)
	if err != nil {
		return err
	}
	req.Header.Set("Authorization", "Bearer "+a.Token)
	req.Header.Set("Content-Type", "application/json")
	res, err := a.http.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if res.StatusCode/100 != 2 {
		return fmt.Errorf("AnyAuth HTTP %d", res.StatusCode)
	}
	return json.NewDecoder(io.LimitReader(res.Body, 1<<20)).Decode(out)
}

func (a *apiClient) register(user, path string) error {
	var d struct {
		ID           string `json:"client_id"`
		Actions      []string
		Requirements map[string]string `json:"action_requirements"`
		Levels       []string          `json:"authentication_levels"`
		Subjects     []struct{ ID, Username string }
		Trust        struct {
			Issuer string
			URL    string `json:"public_url"`
			Keys   []struct {
				Kid string
				PEM string `json:"public_key_pem"`
			}
		} `json:"trusted_keys"`
	}
	if err := a.call(context.Background(), "client", nil, &d); err != nil {
		return err
	}
	if d.ID != a.ClientID || strings.TrimSuffix(d.Trust.URL, "/") != a.API || !slices.Contains(d.Actions, action) {
		return errors.New("check client ID, API origin and session.login permission")
	}
	for _, s := range d.Subjects {
		if s.Username == user {
			a.SubjectID = s.ID
		}
	}
	if a.SubjectID == "" {
		return errors.New("user not authorized")
	}
	minLevel := d.Requirements[action]
	if minLevel == "" {
		minLevel = "confirm"
	}
	if a.Level == "" {
		a.Level = minLevel
	}
	ranks := []string{"confirm", "password", "bio"}
	if methods[minLevel] == "" || slices.Index(ranks, a.Level) < slices.Index(ranks, minLevel) || !slices.Contains(d.Levels, a.Level) {
		return errors.New("authentication level not allowed")
	}
	a.Issuer = d.Trust.Issuer
	a.Keys = make(map[string]string)
	for _, k := range d.Trust.Keys {
		a.Keys[k.Kid] = k.PEM
	}
	if err := a.validate(); err != nil {
		return err
	}
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	f, err := os.CreateTemp(dir, ".protector-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	enc := json.NewEncoder(f)
	enc.SetIndent("", "  ")
	err = enc.Encode(a.config)
	closeErr := f.Close()
	if err != nil {
		return err
	}
	if closeErr != nil {
		return closeErr
	}
	if err = os.Rename(f.Name(), path); err != nil {
		return err
	}
	log.Printf("bound %s (%s), %s, config %s", user, a.SubjectID, a.Level, path)
	return nil
}

type claims = jwt.MapClaims

func number(c claims, k string) int64 {
	n, ok := c[k].(json.Number)
	if !ok {
		return -1
	}
	i, err := n.Int64()
	if err != nil {
		return -1
	}
	return i
}

func (a *apiClient) verify(raw, typ string, want claims) (claims, error) {
	tok, err := jwt.Parse(raw, func(t *jwt.Token) (any, error) {
		for _, name := range []string{"jku", "jwk", "x5u", "crit"} {
			if _, found := t.Header[name]; found {
				return nil, invalid
			}
		}
		kid, _ := t.Header["kid"].(string)
		if a.keys[kid] == nil {
			return nil, invalid
		}
		return a.keys[kid], nil
	}, jwt.WithValidMethods([]string{"ES256"}), jwt.WithJSONNumber(), jwt.WithIssuer(a.Issuer), jwt.WithExpirationRequired())
	if err != nil || !tok.Valid {
		return nil, invalid
	}
	c := tok.Claims.(claims)
	now := time.Now().Unix()
	iat, exp := number(c, "iat"), number(c, "exp")
	if c["typ"] != typ || c["iss"] != a.Issuer || iat < 0 || iat > now+5 || exp <= iat || exp <= now {
		return nil, invalid
	}
	if _, ok := c["nbf"]; ok && (number(c, "nbf") < 0 || number(c, "nbf") > now) {
		return nil, invalid
	}
	for k, v := range want {
		if !reflect.DeepEqual(c[k], v) {
			return nil, invalid
		}
	}
	return c, nil
}

type attempt struct {
	ID              string `json:"request_id"`
	Hash            string `json:"request_hash"`
	Code            string `json:"binding_code"`
	JWS             string `json:"request_jws"`
	kind, nonce     string
	issued, expires int64
	next            time.Time
}

func (a *apiClient) create(ctx context.Context, kind string) (*attempt, error) {
	p := &attempt{kind: kind, nonce: random()}
	body := claims{"subject_id": a.SubjectID, "action": action, "required_level": a.Level,
		"required_method": methods[a.Level], "required_assurance": "device_key", "client_nonce": p.nonce,
		"title": "签发网站访问凭据", "description": fmt.Sprintf("%s · %s · %d 秒，请核对匹配码", a.Site, kind, a.TTL),
		"context": map[string]any{"site": a.Site, "credential": kind, "ttl_seconds": strconv.Itoa(a.TTL)}, "expires_in": 120}
	if err := a.call(ctx, "requests", body, p); err != nil {
		return nil, err
	}
	if !uuid.MatchString(p.ID) || !codePattern.MatchString(p.Code) || digest(p.JWS) != p.Hash {
		return nil, invalid
	}
	delete(body, "expires_in")
	body["request_id"], body["client_id"], body["binding_code"] = p.ID, a.ClientID, p.Code
	c, err := a.verify(p.JWS, "3a.request.v1", body)
	if err != nil {
		return nil, err
	}
	p.issued, p.expires = number(c, "iat"), number(c, "exp")
	if p.expires-p.issued > 120 {
		return nil, invalid
	}
	return p, nil
}

func (a *apiClient) check(ctx context.Context, p *attempt) (int, error) {
	path := "requests/" + p.ID
	var status struct {
		Status string
		ID     string `json:"request_id"`
		Hash   string `json:"request_hash"`
	}
	if err := a.call(ctx, path, nil, &status); err != nil {
		return 502, err
	}
	if status.ID != p.ID || status.Hash != p.Hash {
		return 502, invalid
	}
	switch status.Status {
	case "pending":
		return 202, nil
	case "approved":
	default:
		return 403, nil
	}
	var grant struct {
		JWS string `json:"grant_jws"`
	}
	if err := a.call(ctx, path+"/consume", claims{"request_hash": p.Hash, "client_nonce": p.nonce}, &grant); err != nil {
		return 502, err
	}
	c, err := a.verify(grant.JWS, "3a.grant.v1", claims{
		"aud": a.ClientID, "sub": a.SubjectID, "request_id": p.ID, "request_hash": p.Hash,
		"client_nonce": p.nonce, "action": action, "auth_level": a.Level, "method": methods[a.Level], "assurance": "device_key",
	})
	if err != nil {
		return 502, err
	}
	iat, exp := number(c, "iat"), number(c, "exp")
	id, _ := c["jti"].(string)
	device, _ := c["device_id"].(string)
	if !uuid.MatchString(id) || !uuid.MatchString(device) || iat < p.issued || iat > time.Now().Unix() || exp > p.expires || exp-iat > 60 {
		return 502, invalid
	}
	return 200, nil
}

type gate struct {
	*apiClient
	proxy          *httputil.ReverseProxy
	site, upstream *url.URL
	cookie         string
	key            []byte
	mu             sync.Mutex
	pending        map[string]*attempt
	nextStart      time.Time
}

func newGate(a *apiClient, idle int) *gate {
	site, _ := origin(a.Site, true)

	g := &gate{apiClient: a, site: site, cookie: "anyauth_access", key: []byte(random()), pending: make(map[string]*attempt)}
	if site.Scheme == "https" {
		g.cookie = "__Host-" + g.cookie
	}
	tr := http.DefaultTransport.(*http.Transport).Clone()
	tr.Proxy = nil
	g.upstream, _ = origin(a.Upstream, true)
	tr.MaxIdleConns = idle
	tr.MaxIdleConnsPerHost = idle
	// MaxConnsPerHost stays zero: size the idle pool, not concurrency.
	g.proxy = &httputil.ReverseProxy{Transport: tr, Rewrite: g.rewrite, ModifyResponse: g.modifyResponse}
	return g
}

func (g *gate) rewrite(p *httputil.ProxyRequest) {
	p.SetURL(g.upstream)
	p.Out.Host = g.site.Host
	p.Out.Header.Set("X-Forwarded-Proto", g.site.Scheme)
	p.Out.Header.Set("X-Forwarded-Host", g.site.Host)
	for name := range p.Out.Header {
		low := strings.ToLower(name)
		if low == "x-real-ip" || strings.HasPrefix(low, "x-anyauth") || strings.HasPrefix(low, "x-auth-request-") {
			p.Out.Header.Del(name)
		}
	}
	if isBearer(p.In) {
		p.Out.Header.Del("Authorization")
	}
	var kept []string
	cookies := p.Out.Header.Values("Cookie")
	p.Out.Header.Del("Cookie")
	for _, line := range cookies {
		for part := range strings.SplitSeq(line, ";") {
			name, _, _ := strings.Cut(part, "=")
			if strings.TrimSpace(name) != g.cookie && strings.TrimSpace(part) != "" {
				kept = append(kept, strings.TrimSpace(part))
			}
		}
	}
	if len(kept) > 0 {
		p.Out.Header.Set("Cookie", strings.Join(kept, "; "))
	}
}

func (g *gate) modifyResponse(res *http.Response) error {
	res.Header.Set("Cache-Control", "private, no-store")
	values := res.Header.Values("Set-Cookie")
	res.Header.Del("Set-Cookie")
	for _, v := range values {
		name, _, _ := strings.Cut(v, "=")
		if strings.TrimSpace(name) != g.cookie {
			res.Header.Add("Set-Cookie", v)
		}
	}
	return nil
}

func isBearer(r *http.Request) bool {
	scheme, _, _ := strings.Cut(r.Header.Get("Authorization"), " ")
	return strings.EqualFold(scheme, "Bearer")
}

func (g *gate) authorized(r *http.Request) bool {
	var raw, kind string
	if len(r.Header.Values("Authorization")) > 1 {
		return false
	}
	if isBearer(r) {
		_, raw, _ = strings.Cut(r.Header.Get("Authorization"), " ")
		kind = "bearer"
	} else {
		c, err := r.Cookie(g.cookie)
		if err != nil {
			return false
		}
		raw, kind = c.Value, "cookie"
	}
	t, err := jwt.Parse(raw, func(*jwt.Token) (any, error) { return g.key, nil },
		jwt.WithValidMethods([]string{"HS256"}), jwt.WithIssuer("upstream-protector"),
		jwt.WithAudience(g.Site), jwt.WithSubject(g.SubjectID), jwt.WithExpirationRequired(), jwt.WithIssuedAt())
	return err == nil && t.Valid && t.Claims.(claims)["kind"] == kind
}

func reply(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	if v != nil {
		json.NewEncoder(w).Encode(v)
	}
}

func (g *gate) setCookie(w http.ResponseWriter, value string, age int) {
	http.SetCookie(w, &http.Cookie{Name: g.cookie, Value: value, Path: "/", MaxAge: age, Secure: g.site.Scheme == "https", HttpOnly: true, SameSite: http.SameSiteLaxMode})
}

func (g *gate) issue(w http.ResponseWriter, kind string) {
	now := time.Now().Unix()
	raw, err := jwt.NewWithClaims(jwt.SigningMethodHS256, claims{
		"iss": "upstream-protector", "sub": g.SubjectID, "aud": g.Site, "kind": kind, "iat": now, "exp": now + int64(g.TTL), "jti": random(),
	}).SignedString(g.key)
	if err != nil {
		reply(w, 500, nil)
		return
	}
	if kind == "bearer" {
		reply(w, 200, claims{"access_token": raw, "expires_in": g.TTL})
		return
	}
	g.setCookie(w, raw, g.TTL)
	reply(w, 200, nil)
}

func (g *gate) allowStart() bool {
	g.mu.Lock()
	defer g.mu.Unlock()
	now := time.Now()
	if now.Before(g.nextStart) {
		return false
	}
	for h, p := range g.pending {
		if p.expires <= now.Unix() {
			delete(g.pending, h)
		}
	}
	if len(g.pending) >= 8 {
		return false
	}
	g.nextStart = now.Add(5 * time.Second)
	return true
}

func (g *gate) save(h string, p *attempt) {
	g.mu.Lock()
	defer g.mu.Unlock()
	g.pending[h] = p
}

// Remove before network I/O, so simultaneous polls cannot consume twice.
func (g *gate) take(h string) (*attempt, int) {
	g.mu.Lock()
	defer g.mu.Unlock()
	p := g.pending[h]
	if p == nil || time.Now().Unix() >= p.expires {
		delete(g.pending, h)
		return nil, 410
	}
	if time.Now().Before(p.next) {
		return nil, 202
	}
	delete(g.pending, h)
	return p, 0
}

func (g *gate) manage(w http.ResponseWriter, r *http.Request) {
	if r.Method != "POST" || r.Header.Get("Origin") != g.Site {
		reply(w, 403, nil)
		return
	}
	value := r.Header.Get("X-AnyAuth")
	switch r.URL.Path {
	case prefix + "/start":
		if value != "cookie" && value != "bearer" {
			reply(w, 400, nil)
			return
		}
		if !g.allowStart() {
			reply(w, 429, nil)
			return
		}
		p, err := g.create(r.Context(), value)
		if err != nil {
			log.Printf("create: %v", err)
			reply(w, 502, nil)
			return
		}
		h := random()
		g.save(h, p)
		reply(w, 201, claims{"handle": h, "code": p.Code, "expires_at": p.expires})
	case prefix + "/poll":
		p, status := g.take(value)
		if p == nil {
			reply(w, status, nil)
			return
		}
		status, err := g.check(r.Context(), p)
		if err != nil {
			log.Printf("approval: %v", err)
		}
		if status == 202 {
			p.next = time.Now().Add(4 * time.Second)
			g.save(value, p)
		}
		if status != 200 {
			reply(w, status, nil)
			return
		}
		g.issue(w, p.kind)
	case prefix + "/logout":
		if value != "cookie" {
			reply(w, 400, nil)
			return
		}
		g.setCookie(w, "", -1)
		reply(w, 200, nil)
	default:
		reply(w, 404, nil)
	}
}

func (g *gate) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if !strings.EqualFold(r.Host, g.site.Host) {
		reply(w, 400, nil)
		return
	}
	if r.URL.Path == prefix || strings.HasPrefix(r.URL.Path, prefix+"/") {
		g.manage(w, r)
		return
	}
	if !g.authorized(r) {
		if r.Method == "GET" && strings.Contains(r.Header.Get("Accept"), "text/html") {
			nonce := random()
			w.Header().Set("Content-Security-Policy", "default-src 'none'; script-src 'nonce-"+nonce+"'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			w.Header().Set("Cache-Control", "no-store")
			w.Header().Set("Referrer-Policy", "no-referrer")
			w.WriteHeader(401)
			io.WriteString(w, strings.ReplaceAll(loginPage, "NONCE", nonce))
		} else {
			reply(w, 401, claims{"error": "approval_required"})
		}
		return
	}
	g.proxy.ServeHTTP(w, r)
}

func run() error {
	if len(os.Args) < 2 {
		return errors.New("usage: upstream-protector cli|serve -h")
	}
	mode := os.Args[1]
	fs := flag.NewFlagSet(mode, flag.ExitOnError)
	path := fs.String("config", "protector.json", "private config file")
	var c config
	switch mode {
	case "cli":
		fs.StringVar(&c.API, "api", "", "AnyAuth HTTPS origin")
		fs.StringVar(&c.ClientID, "client-id", "", "Web Client ID")
		user := fs.String("user", "", "authorized username")
		fs.StringVar(&c.Site, "site", "http://127.0.0.1:8081", "public origin")
		fs.StringVar(&c.Upstream, "upstream", "http://127.0.0.1:8080", "upstream origin")
		fs.IntVar(&c.Port, "port", 8081, "loopback port")
		fs.IntVar(&c.TTL, "ttl", 900, "credential lifetime in seconds")
		fs.StringVar(&c.Level, "level", "", "confirm, password or bio (default application minimum)")
		fs.StringVar(&c.CA, "ca", "", "AnyAuth CA bundle")
		fs.Parse(os.Args[2:])
		if *user == "" || c.API == "" || c.ClientID == "" {
			fs.Usage()
			return errors.New("missing registration fields")
		}
		if c.CA != "" {
			abs, err := filepath.Abs(c.CA)
			if err != nil {
				return err
			}
			c.CA = abs
		}
		if term.IsTerminal(int(os.Stdin.Fd())) {
			fmt.Fprint(os.Stderr, "Client Token: ")
			secret, err := term.ReadPassword(int(os.Stdin.Fd()))
			fmt.Fprintln(os.Stderr)
			if err != nil {
				return err
			}
			c.Token = strings.TrimSpace(string(secret))
		} else {
			s := bufio.NewScanner(os.Stdin)
			if !s.Scan() {
				return errors.New("expected client token on stdin")
			}
			c.Token = strings.TrimSpace(s.Text())
		}
		a, err := connect(c)
		if err != nil {
			return err
		}
		return a.register(*user, *path)
	case "serve":
		idle := fs.Int("idle-conns", 128, "maximum idle upstream connections")
		fs.Parse(os.Args[2:])
		f, err := os.Open(*path)
		if err != nil {
			return err
		}
		defer f.Close()
		info, err := f.Stat()
		if err != nil {
			return err
		}
		if info.Mode().Perm()&0077 != 0 {
			return errors.New("config must be private (chmod 600)")
		}
		if err = json.NewDecoder(f).Decode(&c); err != nil {
			return err
		}
		a, err := connect(c)
		if err != nil {
			return err
		}
		if err = a.validate(); err != nil {
			return err
		}
		if *idle < 1 {
			return errors.New("idle-conns must be positive")
		}
		srv := &http.Server{Addr: fmt.Sprintf("127.0.0.1:%d", c.Port), Handler: newGate(a, *idle), ReadHeaderTimeout: 10 * time.Second, IdleTimeout: 90 * time.Second}
		ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, os.Interrupt)
		defer stop()
		done := make(chan error, 1)
		go func() { done <- srv.ListenAndServe() }()
		log.Printf("listening on %s for %s", srv.Addr, c.Site)
		select {
		case err := <-done:
			return err
		case <-ctx.Done():
			drain, cancel := context.WithTimeout(context.Background(), 30*time.Second)
			defer cancel()
			return srv.Shutdown(drain)
		}
	default:
		return errors.New("usage: upstream-protector cli|serve -h")
	}
}
func main() {
	if err := run(); err != nil {
		log.Fatal(err)
	}
}

const loginPage = `<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AnyAuth · 访问确认</title>
<style>
body{margin:0;background:#f1f5fa;color:#132f46;display:grid;place-items:center;min-height:100svh;font:16px/1.65 system-ui}
main{width:min(85vw,360px);padding:32px 6px;text-align:center}
small{color:#00695d;font-weight:700;letter-spacing:.12em}
h1{font-size:26px;margin:12px 0}
p{color:#536475}
strong{display:block;letter-spacing:.18em;font: bold 40px monospace}
button{font:inherit;border:0;background:#00695d;color:white;border-radius:10px;padding:12px 28px;cursor:pointer}
</style>
<main>
<small>AnyAuth</small>
<h1>需要手机确认</h1>
<div id="site"></div>
<p id="message" role="status">请在本人发起访问时申请登录。</p>
<strong id="code"></strong>
<button id="start">申请访问</button>
</main>
<script nonce="NONCE">
const button = document.querySelector('#start'), message = document.querySelector('#message')
const code = document.querySelector('#code')
document.querySelector('#site').textContent = location.host
function post(path, value) {
  return fetch('/_cgi_auth/' + path, {method:'POST', headers:{'X-AnyAuth':value}, redirect:'error'})
}
button.onclick = async () => {
  button.hidden = true
  message.textContent = '正在申请…'
  try {
    const res = await post('start', 'cookie')
    if (res.status === 429) throw Error('申请过于频繁，请稍后重试。')
    if (res.status !== 201) throw Error('无法创建请求，请稍后重试。')
    const data = await res.json()
    code.textContent = data.code
    message.textContent = '打开 AnyAuth，核对站点和匹配码后批准。'
    while (Date.now() < data.expires_at * 1000) {
      await new Promise(resolve => setTimeout(resolve, 5000))
      const poll = await post('poll', data.handle)
      if (poll.status === 200) return location.reload()
      if (poll.status !== 202) throw Error('访问未获批准或请求已失效。')
    }
    throw Error('请求已过期。')
  } catch (error) {
    code.textContent = ''
    message.textContent = error.message
    button.hidden = false
  }
}
</script>
</html>
`
