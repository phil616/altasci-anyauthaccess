import { useEffect, useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import { CacheProvider } from "@emotion/react";
import createCache from "@emotion/cache";
import {
  Alert,
  AppBar,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  Container,
  CssBaseline,
  Divider,
  MenuItem,
  Stack,
  TextField,
  ThemeProvider,
  Toolbar,
  Typography,
  createTheme,
} from "@mui/material";
import ShieldOutlined from "@mui/icons-material/ShieldOutlined";
import RefreshOutlined from "@mui/icons-material/RefreshOutlined";
type Item = Record<string, any>;
const levels: Record<string, string> = {
  confirm: "确认级 · 点击确认",
  password: "密码级 · 系统锁屏凭据",
  bio: "生物级 · 强生物识别",
};
const names: Record<string, string> = {
  pending: "等待 Android 确认",
  approved: "已批准，等待执行",
  done: "授权验证通过 · 已删除",
  denied: "用户已拒绝",
  cancelled: "已取消",
  expired: "请求已过期",
  uncertain: "执行未确认",
  failed: "操作失败",
  creating: "正在发起",
  executing: "验证授权并执行中",
};
const theme = createTheme({
  palette: { primary: { main: "#194f45" }, background: { default: "#f4f7f6" } },
  typography: {
    fontFamily: 'Inter,"Noto Sans SC",system-ui,sans-serif',
    h4: { fontWeight: 750 },
    h6: { fontWeight: 650 },
    button: { textTransform: "none", fontWeight: 600 },
  },
  shape: { borderRadius: 12 },
  components: {
    MuiButton: { defaultProps: { disableElevation: true } },
    MuiTextField: { defaultProps: { fullWidth: true, size: "small" } },
    MuiCard: {
      defaultProps: { variant: "outlined" },
      styleOverrides: { root: { borderColor: "#e0e8e3" } },
    },
  },
});
let csrf = "";
async function api(path: string, method = "GET", body?: unknown) {
  const r = await fetch("/api" + path, {
    method,
    credentials: "same-origin",
    cache: "no-store",
    headers:
      method === "GET"
        ? {}
        : {
            "Content-Type": "application/json",
            "X-Example-Request": "browser",
            "X-CSRF-Token": csrf,
          },
    body: method === "GET" ? undefined : JSON.stringify(body || {}),
  });
  const data = await r.json();
  if (!r.ok) {
    if (data.error?.code === "LOGIN_REQUIRED")
      window.dispatchEvent(new Event("session-expired"));
    throw new Error(data.error?.message || "请求失败");
  }
  return data;
}
function App() {
  const [session, setSession] = useState<Item | null>(null),
    [config, setConfig] = useState<Item | null>(null),
    [notes, setNotes] = useState<Item[]>([]),
    [operations, setOperations] = useState<Item[]>([]),
    [subject, setSubject] = useState(""),
    [level, setLevel] = useState("confirm"),
    [message, setMessage] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const acting = useRef(false);
  async function refresh(poll = false) {
    if (poll) {
      const rows = await api("/operations");
      for (const op of rows.items.filter((o: Item) => o.phase === "waiting"))
        await api("/operations/" + op.id);
    }
    const [n, o] = await Promise.all([api("/notes"), api("/operations")]);
    setNotes(n.items);
    setOperations(o.items);
  }
  async function enter(s: Item) {
    csrf = s.csrf;
    setSession(s);
    if (!s.authenticated) {
      setConfig(null);
      return;
    }
    const c = await api("/config");
    setConfig(c);
    setSubject(c.subject_id || c.subjects[0].id);
    setLevel(c.minimum_level);
    await refresh();
  }
  useEffect(() => {
    let live = true;
    api("/session")
      .then((s) => {
        if (live) return enter(s);
      })
      .catch((e) => live && setError(e.message));
    const expired = () => {
      csrf = "";
      setSession(null);
      setConfig(null);
      setOperations([]);
    };
    window.addEventListener("session-expired", expired);
    return () => {
      live = false;
      window.removeEventListener("session-expired", expired);
    };
  }, []);
  useEffect(() => {
    if (!config) return;
    let polling = false;
    const timer = setInterval(async () => {
      if (polling || acting.current || document.hidden) return;
      polling = true;
      try {
        await refresh(true);
      } catch (e) {
        setError((e as Error).message);
      } finally {
        polling = false;
      }
    }, 5000);
    return () => clearInterval(timer);
  }, [config]);
  async function act(task: () => Promise<void>) {
    if (acting.current) return;
    acting.current = true;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await task();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      acting.current = false;
      setBusy(false);
    }
  }
  function login(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget,
      password = new FormData(form).get("password");
    form.reset();
    void act(async () => {
      const s = await api("/login", "POST", { password });
      await enter({ ...session, ...s, authenticated: true });
    });
  }
  function create(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget,
      d = new FormData(form);
    void act(async () => {
      await api("/notes", "POST", {
        title: d.get("title"),
        body: d.get("body"),
      });
      form.reset();
      await refresh();
      setMessage("笔记已保存，可以请求删除。");
    });
  }
  return (
    <>
      <AppBar
        position="static"
        color="transparent"
        elevation={0}
        sx={{ bgcolor: "white", borderBottom: "1px solid #e0e8e3" }}
      >
        <Toolbar sx={{ gap: 1.5 }}>
          <ShieldOutlined color="primary" />
          <Typography variant="h6" sx={{ flexGrow: 1 }}>
            AnyAuth / 笔记工作台
          </Typography>
          {config && session?.password_required && (
            <Button
              disabled={busy}
              onClick={() =>
                void act(async () => {
                  await api("/logout", "POST");
                  csrf = "";
                  setConfig(null);
                  setSession({ authenticated: false, password_required: true });
                })
              }
            >
              退出登录
            </Button>
          )}
        </Toolbar>
      </AppBar>
      <Container maxWidth="lg" sx={{ py: { xs: 3, md: 5 } }}>
        {error && (
          <Alert severity="error" sx={{ mb: 2 }}>
            {error}
          </Alert>
        )}
        {message && (
          <Alert severity="success" sx={{ mb: 2 }}>
            {message}
          </Alert>
        )}
        {!config ? (
          <Card sx={{ maxWidth: 460, mx: "auto", mt: 8 }}>
            <CardContent sx={{ p: 4 }}>
              <Typography variant="h4" component="h1" sx={{ mb: 2 }}>
                客户端访问
              </Typography>
              {session?.password_required ? (
                <Stack component="form" onSubmit={login} sx={{ gap: 3 }}>
                  <Typography color="text.secondary">
                    输入此业务客户端的访问密码。
                  </Typography>
                  <TextField
                    type="password"
                    label="访问密码"
                    name="password"
                    required
                    autoComplete="current-password"
                  />
                  <Button variant="contained" type="submit" disabled={busy}>
                    进入工作台
                  </Button>
                </Stack>
              ) : (
                <Typography color="text.secondary">正在连接服务…</Typography>
              )}
            </CardContent>
          </Card>
        ) : (
          <>
            <Stack
              direction={{ xs: "column", sm: "row" }}
              sx={{ justifyContent: "space-between", gap: 2, mb: 3 }}
            >
              <Box>
                <Typography variant="overline" color="text.secondary">
                  CONNECTED AUTHORIZATION
                </Typography>
                <Typography variant="h4" component="h1">
                  笔记工作台
                </Typography>
                <Typography color="text.secondary" sx={{ mt: 1 }}>
                  创建笔记，发起审批，在个人 Android 认证后执行删除。
                </Typography>
              </Box>
              <Button
                startIcon={<RefreshOutlined />}
                disabled={busy}
                onClick={() => void act(() => refresh(true))}
              >
                刷新状态
              </Button>
            </Stack>
            <Card sx={{ mb: 3 }}>
              <CardContent>
                <Stack
                  direction={{ xs: "column", md: "row" }}
                  sx={{ gap: 2, alignItems: { md: "center" } }}
                >
                  <Box sx={{ flex: 1, minWidth: 0 }}>
                    <Chip
                      size="small"
                      color="success"
                      variant="outlined"
                      label="已连接 AnyAuth"
                    />
                    <Typography
                      variant="body2"
                      sx={{ mt: 1, overflowWrap: "anywhere" }}
                    >
                      <a
                        href={config.auth_url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        {config.auth_url}
                      </a>
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      操作 {config.action} · 最低要求{" "}
                      {levels[config.minimum_level]}
                    </Typography>
                  </Box>
                  <TextField
                    select
                    label="审批用户"
                    value={subject}
                    onChange={(e) => setSubject(e.target.value)}
                    sx={{ maxWidth: { md: 260 } }}
                  >
                    {config.subjects.map((s: Item) => (
                      <MenuItem key={s.id} value={s.id}>
                        {s.display_name || s.username} (@{s.username})
                      </MenuItem>
                    ))}
                  </TextField>
                  <TextField
                    select
                    label="认证等级"
                    value={level}
                    onChange={(e) => setLevel(e.target.value)}
                    sx={{ maxWidth: { md: 260 } }}
                  >
                    {Object.keys(levels).map((l, i) => (
                      <MenuItem
                        key={l}
                        value={l}
                        disabled={
                          !config.authentication_levels.includes(l) ||
                          i < Object.keys(levels).indexOf(config.minimum_level)
                        }
                      >
                        {levels[l]}
                      </MenuItem>
                    ))}
                  </TextField>
                </Stack>
              </CardContent>
            </Card>
            <Box
              sx={{
                display: "grid",
                gridTemplateColumns: { xs: "1fr", md: "340px 1fr" },
                gap: 3,
                alignItems: "start",
              }}
            >
              <Card>
                <CardContent>
                  <Typography variant="h6" component="h2" sx={{ mb: 2 }}>
                    新建笔记
                  </Typography>
                  <Stack component="form" onSubmit={create} sx={{ gap: 2 }}>
                    <TextField
                      name="title"
                      label="标题"
                      required
                      slotProps={{ htmlInput: { maxLength: 100 } }}
                    />
                    <TextField
                      name="body"
                      label="内容"
                      multiline
                      minRows={5}
                      slotProps={{ htmlInput: { maxLength: 4000 } }}
                    />
                    <Button type="submit" variant="contained" disabled={busy}>
                      保存笔记
                    </Button>
                  </Stack>
                  <Divider sx={{ my: 3 }} />
                  <Typography variant="body2" color="text.secondary">
                    Android
                    根据等级弹出系统认证。批准后，本客户端验签再执行删除。
                  </Typography>
                  <Button
                    href={config.auth_url + "/devices"}
                    target="_blank"
                    sx={{ mt: 1 }}
                  >
                    管理认证设备
                  </Button>
                </CardContent>
              </Card>
              <Stack sx={{ gap: 3 }}>
                <Card>
                  <CardContent>
                    <Typography variant="h6" component="h2" sx={{ mb: 2 }}>
                      我的笔记
                    </Typography>
                    <Stack sx={{ gap: 2 }}>
                      {notes.length ? (
                        notes.map((note) => (
                          <Box
                            key={note.id}
                            data-note={note.id}
                            sx={{
                              border: "1px solid #e0e8e3",
                              borderRadius: 2,
                              p: 2,
                            }}
                          >
                            <Typography variant="h6" component="h3">
                              {note.title}
                            </Typography>
                            <Typography
                              sx={{
                                my: 1,
                                whiteSpace: "pre-wrap",
                                overflowWrap: "anywhere",
                              }}
                              color="text.secondary"
                            >
                              {note.body}
                            </Typography>
                            <Button
                              color="error"
                              disabled={busy}
                              onClick={() =>
                                void act(async () => {
                                  await api(
                                    "/notes/" + note.id + "/delete-request",
                                    "POST",
                                    {
                                      subject_id: subject,
                                      required_level: level,
                                    },
                                  );
                                  await refresh();
                                  setMessage(
                                    "审批请求已发送，请在 Android 核对匹配码。",
                                  );
                                })
                              }
                            >
                              请求删除
                            </Button>
                          </Box>
                        ))
                      ) : (
                        <Typography color="text.secondary">
                          暂无笔记。创建一条笔记开始测试。
                        </Typography>
                      )}
                    </Stack>
                  </CardContent>
                </Card>
                <Card>
                  <CardContent>
                    <Typography variant="h6" component="h2" sx={{ mb: 2 }}>
                      审批与执行记录
                    </Typography>
                    <Stack sx={{ gap: 2 }}>
                      {operations.length ? (
                        operations.map((op) => {
                          const status =
                            op.phase === "waiting" ? op.status : op.phase;
                          return (
                            <Box
                              data-operation={op.id}
                              key={op.id}
                              sx={{
                                p: 2,
                                border: "1px solid #e0e8e3",
                                borderRadius: 2,
                              }}
                            >
                              <Stack
                                direction="row"
                                sx={{
                                  flexWrap: "wrap",
                                  gap: 1,
                                  alignItems: "center",
                                  justifyContent: "space-between",
                                }}
                              >
                                <Typography component="h3" variant="subtitle1">
                                  删除：{op.title}
                                </Typography>
                                <Chip
                                  size="small"
                                  variant="outlined"
                                  color={
                                    status === "done" ? "success" : "default"
                                  }
                                  label={names[status] || status}
                                />
                              </Stack>
                              <Typography
                                variant="caption"
                                color="text.secondary"
                              >
                                {levels[op.required_level]}
                              </Typography>
                              {op.binding_code && (
                                <Typography
                                  className="binding"
                                  aria-label="匹配码"
                                  sx={{
                                    fontSize: 28,
                                    fontFamily: "monospace",
                                    letterSpacing: ".14em",
                                    my: 1,
                                  }}
                                >
                                  {op.binding_code}
                                </Typography>
                              )}
                              {op.error && (
                                <Alert severity="warning">{op.error}</Alert>
                              )}
                              {op.result && (
                                <Typography
                                  className="receipt"
                                  variant="body2"
                                  sx={{ my: 1, overflowWrap: "anywhere" }}
                                >
                                  实际删除时间：
                                  {new Date(
                                    op.result.deleted_at,
                                  ).toLocaleString()}
                                  <br />
                                  授权记录：{op.result.grant_id}
                                </Typography>
                              )}
                              <Typography
                                variant="caption"
                                sx={{
                                  display: "block",
                                  overflowWrap: "anywhere",
                                }}
                                color="text.secondary"
                              >
                                请求 ID：{op.request_id || "未创建"}
                              </Typography>
                              <Stack direction="row" sx={{ gap: 1, mt: 1 }}>
                                {op.phase === "waiting" &&
                                  (op.status === "approved" ? (
                                    <Button
                                      variant="contained"
                                      disabled={busy}
                                      onClick={() =>
                                        void act(async () => {
                                          await api(
                                            "/operations/" + op.id + "/execute",
                                            "POST",
                                          );
                                          await refresh();
                                          setMessage(
                                            "授权验证通过，笔记已实际删除。",
                                          );
                                        })
                                      }
                                    >
                                      验证授权并删除
                                    </Button>
                                  ) : op.status === "pending" ? (
                                    <Button
                                      disabled={busy}
                                      onClick={() =>
                                        void act(async () => {
                                          await api(
                                            "/operations/" + op.id + "/cancel",
                                            "POST",
                                          );
                                          await refresh();
                                        })
                                      }
                                    >
                                      取消请求
                                    </Button>
                                  ) : null)}
                              </Stack>
                            </Box>
                          );
                        })
                      ) : (
                        <Typography color="text.secondary">
                          还没有审批记录。
                        </Typography>
                      )}
                    </Stack>
                  </CardContent>
                </Card>
              </Stack>
            </Box>
          </>
        )}
      </Container>
      <Typography
        component="footer"
        variant="caption"
        color="text.secondary"
        sx={{ display: "block", textAlign: "center", py: 2 }}
      >
        © 2026 @phil616 · 本软件不提供担保 · 遵循许可可再分发 ·{" "}
        <a href="/assets/LICENSE.txt" target="_blank" rel="noopener noreferrer">
          AGPL-3.0-or-later
        </a>{" · "}
        <a
          href={import.meta.env.VITE_SOURCE_URL || "https://github.com/phil616/altasci-anyauthaccess"}
          target="_blank"
          rel="noopener noreferrer"
        >
          获取源码
        </a>
      </Typography>
    </>
  );
}
const cache = createCache({
  key: "anyauth-example",
  nonce: document.querySelector<HTMLMetaElement>('meta[name="csp-nonce"]')
    ?.content,
});
createRoot(document.getElementById("root")!).render(
  <CacheProvider value={cache}>
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <App />
    </ThemeProvider>
  </CacheProvider>,
);
