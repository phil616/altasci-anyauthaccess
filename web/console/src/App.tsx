import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import {
  Alert,
  AppBar,
  Avatar,
  Box,
  Button,
  Card,
  CardContent,
  Checkbox,
  Chip,
  Divider,
  Drawer,
  FormControl,
  FormControlLabel,
  IconButton,
  InputLabel,
  List,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  MenuItem,
  Select,
  Snackbar,
  Stack,
  TextField,
  Toolbar,
  Typography,
} from "@mui/material";
import DashboardOutlined from "@mui/icons-material/DashboardOutlined";
import DevicesOutlined from "@mui/icons-material/DevicesOutlined";
import FactCheckOutlined from "@mui/icons-material/FactCheckOutlined";
import SecurityOutlined from "@mui/icons-material/SecurityOutlined";
import PeopleOutline from "@mui/icons-material/GroupOutlined";
import AppsOutlined from "@mui/icons-material/AppsOutlined";
import HistoryOutlined from "@mui/icons-material/HistoryOutlined";
import MenuOutlined from "@mui/icons-material/MenuOutlined";
import LogoutOutlined from "@mui/icons-material/LogoutOutlined";
import AddOutlined from "@mui/icons-material/AddOutlined";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, Navigate, Route, Routes, useLocation } from "react-router-dom";
import {
  api,
  apiBaseURL,
  levelNames,
  time,
  type Page,
  type Row,
  type Session,
  type User,
} from "./api";
import {
  Empty,
  Failure,
  FormDialog,
  Heading,
  Level,
  Loading,
  Pager,
  Password,
  Records,
  Section,
  SecretField,
  Status,
} from "./components";
import { Applications, Audit, Users } from "./AdminPages";
import { Security } from "./Security";
import { Brand } from "./Brand";
const navigation = [
  { path: "/", label: "工作概览", icon: <DashboardOutlined /> },
  { path: "/devices", label: "认证设备", icon: <DevicesOutlined /> },
  { path: "/requests", label: "审批记录", icon: <FactCheckOutlined /> },
  { path: "/security", label: "账户安全", icon: <SecurityOutlined /> },
  { path: "/users", label: "用户管理", icon: <PeopleOutline />, admin: true },
  {
    path: "/applications",
    label: "接入应用",
    icon: <AppsOutlined />,
    admin: true,
  },
  { path: "/audit", label: "审计日志", icon: <HistoryOutlined />, admin: true },
];
type Notify = (message: string) => void;
const value = (form: FormData, name: string) => String(form.get(name) || "");
export default function App() {
  const client = useQueryClient();
  const session = useQuery<Session | null>({
    queryKey: ["session"],
    queryFn: () => api<Session>("/auth/me"),
    staleTime: 60000,
  });
  const [toast, setToast] = useState("");
  useEffect(() => {
    const expired = () => {
      client.removeQueries({ predicate: (q) => q.queryKey[0] !== "session" });
      client.setQueryData(["session"], null);
    };
    window.addEventListener("anyauth:session-expired", expired);
    return () => window.removeEventListener("anyauth:session-expired", expired);
  }, [client]);
  function authenticated(data: Session) {
    client.removeQueries({ predicate: (q) => q.queryKey[0] !== "session" });
    client.setQueryData(["session"], data);
  }
  async function logout() {
    try {
      await api("/auth/logout", "POST");
      authenticated(null as unknown as Session);
    } catch (e) {
      setToast((e as Error).message);
    }
  }
  if (session.isPending) return <Loading />;
  return (
    <>
      {!session.data ? (
        <Login onLogin={authenticated} />
      ) : session.data.user.must_change_password ? (
        <PasswordSetup user={session.data.user} onComplete={authenticated} />
      ) : (
        <Console
          user={session.data.user}
          onLogout={logout}
          onSession={authenticated}
          notify={setToast}
        />
      )}
      <Typography
        component="footer"
        variant="caption"
        color="text.secondary"
        sx={{ textAlign: "center", py: 2, ml: session.data ? { md: "248px" } : 0 }}
      >
        © 2026 @phil616 · 本软件不提供担保 · 遵循许可可再分发 ·{" "}
        <a
          href="https://github.com/phil616/altasci-anyauthaccess/blob/HEAD/LICENSE"
          target="_blank"
          rel="noopener noreferrer"
        >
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
      <Snackbar
        open={Boolean(toast)}
        autoHideDuration={5000}
        onClose={() => setToast("")}
        message={toast}
      />
    </>
  );
}
function Login({ onLogin }: { onLogin: (data: Session) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    setBusy(true);
    setError("");
    try {
      onLogin(
        await api<Session>("/auth/login", "POST", {
          username: value(data, "username"),
          password: value(data, "password"),
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      (form.elements.namedItem("password") as HTMLInputElement).value = "";
      setBusy(false);
    }
  }
  return (
    <Box
      sx={{
        minHeight: "100dvh",
        display: "grid",
        placeItems: "center",
        px: 3,
        py: 5,
      }}
    >
      <Box
        component="form"
        onSubmit={submit}
        sx={{
          maxWidth: 420,
          width: "100%",
        }}
      >
        <Typography variant="h4" component="h1" sx={{ mb: 4, textAlign: "center" }}>
          AnyAuth 管理平台
        </Typography>
        <Stack sx={{ gap: 2.5 }}>
          {error && <Alert severity="error">{error}</Alert>}
          <TextField
            label="用户名"
            name="username"
            autoComplete="username"
            required
            slotProps={{ htmlInput: { maxLength: 100 } }}
          />
          <Password label="账户密码" />
          <Button
            size="large"
            type="submit"
            variant="contained"
            disabled={busy}
          >
            {busy ? "正在登录…" : "登录"}
          </Button>
        </Stack>
      </Box>
    </Box>
  );
}
function PasswordSetup({
  user,
  onComplete,
}: {
  user: User;
  onComplete: (data: Session) => void;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    if (value(form, "new_password") !== value(form, "confirm_password")) {
      setError("两次输入的新密码不一致");
      return;
    }
    setBusy(true);
    try {
      onComplete(
        await api<Session>("/auth/password", "POST", {
          current_password: value(form, "current_password"),
          new_password: value(form, "new_password"),
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Box sx={{ maxWidth: 520, mx: "auto", p: 3, mt: 8 }}>
      <Card>
        <CardContent sx={{ p: 4 }}>
          <Typography variant="h4" component="h1">
            设置你的个人密码
          </Typography>
          <Typography color="text.secondary" sx={{ my: 2 }}>
            你好，{user.display_name}。首次登录需要修改管理员分配的初始密码。
          </Typography>
          <Stack component="form" onSubmit={submit} sx={{ gap: 2 }}>
            {error && <Alert severity="error">{error}</Alert>}
            <Password label="当前初始密码" name="current_password" />
            <Password label="新的个人密码" name="new_password" newPassword />
            <Password
              label="再次输入新密码"
              name="confirm_password"
              newPassword
            />
            <Button type="submit" disabled={busy} variant="contained">
              保存并进入控制台
            </Button>
          </Stack>
        </CardContent>
      </Card>
    </Box>
  );
}
function Console({
  user,
  onLogout,
  onSession,
  notify,
}: {
  user: User;
  onLogout: () => void;
  onSession: (data: Session) => void;
  notify: Notify;
}) {
  const [mobile, setMobile] = useState(false);
  const [bind, setBind] = useState(false);
  const [enrollment, setEnrollment] = useState<Row | null>(null);
  const location = useLocation();
  const admin = user.role === "admin";
  const nav = (
    <Box sx={{ p: 2 }}>
      <Box sx={{ px: 2, py: 3 }}>
        <Brand />
      </Box>
      <Typography variant="overline" color="text.secondary" sx={{ px: 2 }}>
        认证工作空间
      </Typography>
      <List sx={{ mt: 1 }}>
        {navigation
          .filter((item) => !item.admin || admin)
          .map((item) => (
            <ListItemButton
              component={Link}
              to={item.path}
              key={item.path}
              selected={location.pathname === item.path}
              onClick={() => setMobile(false)}
              sx={{
                mb: 0.5,
                borderRadius: 2,
                "&.Mui-selected": { bgcolor: "#e8eeff", color: "primary.main" },
              }}
            >
              <ListItemIcon sx={{ minWidth: 38, color: "inherit" }}>
                {item.icon}
              </ListItemIcon>
              <ListItemText primary={item.label} />
            </ListItemButton>
          ))}
      </List>
      <Button startIcon={<LogoutOutlined />} onClick={onLogout} sx={{ display: { xs: "flex", md: "none" }, mx: 2 }}>退出登录</Button>
      <Divider sx={{ my: 3 }} />
      <Box sx={{ px: 2 }}>
        <Typography variant="caption" color="text.secondary">
          认证策略
        </Typography>
        <Stack sx={{ gap: 1, mt: 2 }}>
          <Level value="confirm" />
          <Level value="password" />
          <Level value="bio" />
        </Stack>
      </Box>
    </Box>
  );
  return (
    <Box sx={{ minHeight: "100dvh" }}>
      <Drawer
        variant="permanent"
        sx={{
          display: { xs: "none", md: "block" },
          "& .MuiDrawer-paper": {
            width: 248,
            boxSizing: "border-box",
            borderColor: "#e2e9e6",
          },
        }}
      >
        {nav}
      </Drawer>
      <Drawer
        open={mobile}
        onClose={() => setMobile(false)}
        sx={{ "& .MuiDrawer-paper": { width: 248 } }}
      >
        {nav}
      </Drawer>
      <AppBar
        position="fixed"
        elevation={0}
        sx={{
          bgcolor: "#ffffffed",
          color: "text.primary",
          borderBottom: "1px solid #e2e9e6",
          width: { md: "calc(100% - 248px)" },
          ml: { md: "248px" },
        }}
      >
        <Toolbar>
          <IconButton
            aria-label="打开导航"
            onClick={() => setMobile(true)}
            sx={{ display: { md: "none" }, mr: 1 }}
          >
            <MenuOutlined />
          </IconButton>
          <Typography color="text.secondary" variant="body2" sx={{ flex: 1 }}>
            {navigation.find((item) => item.path === location.pathname)
              ?.label || "认证控制台"}
          </Typography>
          <Chip
            size="small"
            variant="outlined"
            label={admin ? "管理员" : "个人账户"}
            sx={{ mr: 2 }}
          />
          <Avatar
            sx={{
              width: 32,
              height: 32,
              fontSize: 14,
              bgcolor: "#e8eeff",
              color: "primary.main",
              mr: 1,
            }}
          >
            {user.display_name.slice(0, 1)}
          </Avatar>
          <Typography
            variant="body2"
            sx={{ display: { xs: "none", sm: "block" }, mr: 2 }}
          >
            {user.display_name}
          </Typography>
          <IconButton aria-label="退出登录" onClick={onLogout}>
            <LogoutOutlined fontSize="small" />
          </IconButton>
        </Toolbar>
      </AppBar>
      <Box
        component="main"
        sx={{
          ml: { md: "248px" },
          pt: 11,
          px: { xs: 2.5, sm: 4, lg: 5 },
          pb: 4,
          minWidth: 0,
        }}
      >
        <Box sx={{ maxWidth: 1400, mx: "auto" }}>
          <Routes>
            <Route
              path="/"
              element={<Overview user={user} onBind={() => setBind(true)} />}
            />
            <Route
              path="/devices"
              element={<Devices onBind={() => setBind(true)} notify={notify} />}
            />
            <Route path="/requests" element={<Requests />} />
            <Route
              path="/security"
              element={
                <Security user={user} onSession={onSession} notify={notify} />
              }
            />
            {admin && (
              <>
                <Route path="/users" element={<Users notify={notify} />} />
                <Route
                  path="/applications"
                  element={<Applications notify={notify} />}
                />
                <Route path="/audit" element={<Audit />} />
              </>
            )}
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ display: "block", mt: 4 }}
          >
            AnyAuth · 设备签名与分级认证 · 浏览器用于管理，具体操作由 Android
            授权
          </Typography>
        </Box>
      </Box>
      <BindDialog
        open={bind}
        user={user}
        onClose={() => setBind(false)}
        onResult={setEnrollment}
      />
      {enrollment && (
        <EnrollmentDialog
          data={enrollment}
          onClose={() => setEnrollment(null)}
        />
      )}
    </Box>
  );
}
function Overview({ user, onBind }: { user: User; onBind: () => void }) {
  const q = useQuery({
    queryKey: ["overview"],
    queryFn: () => api("/overview"),
  });
  const data = q.data;
  return (
    <>
      <Heading
        title={`你好，${user.display_name}`}
        description="在这里了解你的认证空间，管理身份与每一次关键授权。"
        action={
          <Button
            variant="contained"
            startIcon={<AddOutlined />}
            onClick={onBind}
          >
            绑定新设备
          </Button>
        }
      />
      {q.isPending ? (
        <Loading />
      ) : q.error ? (
        <Failure error={q.error} />
      ) : (
        data && (
          <>
            <Box
              sx={[
                {
                  gridTemplateColumns: {
                    xs: "repeat(2,1fr)",
                    lg: "repeat(4,1fr)",
                  },
                },
                { display: "grid", gap: 2, mb: 3 },
              ]}
            >
              {[
                ["有效设备", data.active_devices],
                ["待审批", data.counts.pending || 0],
                ["已消费授权", data.counts.consumed || 0],
                [
                  user.role === "admin" ? "活跃用户" : "已拒绝",
                  user.role === "admin"
                    ? data.active_users
                    : data.counts.denied || 0,
                ],
              ].map(([title, count]) => (
                <Card key={String(title)}>
                  <CardContent>
                    <Typography color="text.secondary" variant="body2">
                      {title}
                    </Typography>
                    <Typography variant="h3" sx={{ mt: 2, fontWeight: 650 }}>
                      {count}
                    </Typography>
                  </CardContent>
                </Card>
              ))}
            </Box>
            <Section
              title="最近审批记录"
              action={
                <Button component={Link} to="/requests">
                  全部记录
                </Button>
              }
            >
              <RequestTable rows={data.recent} />
            </Section>
            <Section title="按操作选择认证保护">
              <Box
                sx={[
                  { gridTemplateColumns: { xs: "1fr", sm: "repeat(3,1fr)" } },
                  { display: "grid", gap: 3, p: 3 },
                ]}
              >
                {Object.entries(levelNames).map(([level, label]) => (
                  <Box key={level}>
                    <Level value={level} />
                    <Typography
                      variant="subtitle1"
                      sx={{ mt: 2, fontWeight: 600 }}
                    >
                      {label}
                    </Typography>
                    <Typography color="text.secondary" variant="body2">
                      {level === "confirm"
                        ? "核对操作后点击确认，设备提交签名。"
                        : level === "password"
                          ? "使用 Android 系统锁屏 PIN、密码或图案。"
                          : "通过系统强生物识别，认证绑定本次签名。"}
                    </Typography>
                  </Box>
                ))}
              </Box>
            </Section>
          </>
        )
      )}
    </>
  );
}
function RequestTable({
  rows,
  onDetail,
}: {
  rows: Row[];
  onDetail?: (row: Row) => void;
}) {
  return (
    <Records
      rows={rows}
      columns={[
        {
          label: "操作",
          render: (r) => (
            <Box>
              <Typography sx={{ fontWeight: 600 }}>{r.title}</Typography>
              <Typography variant="caption" color="text.secondary">
                {r.application} · {r.action}
              </Typography>
            </Box>
          ),
        },
        { label: "用户", render: (r) => r.user },
        { label: "等级", render: (r) => <Level value={r.required_level} /> },
        { label: "状态", render: (r) => <Status value={r.status} /> },
        {
          label: "时间",
          render: (r) => (
            <Typography variant="caption" sx={{ whiteSpace: "nowrap" }}>
              {time(r.created_at)}
            </Typography>
          ),
        },
        ...(onDetail
          ? [
              {
                label: "",
                render: (r: Row) => (
                  <Button onClick={() => onDetail(r)}>详情</Button>
                ),
              },
            ]
          : []),
      ]}
    />
  );
}
function Requests() {
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState("");
  const [detail, setDetail] = useState<Row | null>(null);
  const q = useQuery({
    queryKey: ["requests", page, status],
    queryFn: () =>
      api<Page>(`/requests?page=${page}${status ? "&status=" + status : ""}`),
  });
  async function open(row: Row) {
    try {
      setDetail(await api("/requests/" + row.id));
    } catch (e) {
      setDetail({ error: (e as Error).message });
    }
  }
  return (
    <>
      <Heading
        title="审批记录"
        description="查看具体操作、认证要求与授权生命周期。"
      />
      <Section
        title="全部审批"
        action={
          <FormControl size="small" sx={{ minWidth: 130 }}>
            <InputLabel id="request-status-label">状态</InputLabel>
            <Select
              labelId="request-status-label"
              label="状态"
              value={status}
              onChange={(e) => {
                setStatus(e.target.value);
                setPage(1);
              }}
            >
              <MenuItem value="">全部状态</MenuItem>
              {[
                "pending",
                "approved",
                "denied",
                "expired",
                "cancelled",
                "consumed",
              ].map((v) => (
                <MenuItem key={v} value={v}>
                  <Status value={v} />
                </MenuItem>
              ))}
            </Select>
          </FormControl>
        }
      >
        {q.isPending ? (
          <Loading />
        ) : q.error ? (
          <Failure error={q.error} />
        ) : (
          <>
            <RequestTable rows={q.data?.items || []} onDetail={open} />
            <Pager total={q.data?.total || 0} page={page} onChange={setPage} />
          </>
        )}
      </Section>
      {detail && (
        <FormDialog
          open
          title="审批请求详情"
          description="请在 Android 核对并完成审批，此页面提供只读记录。"
          onClose={() => setDetail(null)}
          submit="关闭"
          onSubmit={async () => {}}
        >
          {detail.error ? (
            <Alert severity="error">{detail.error}</Alert>
          ) : (
            <>
              <Typography variant="h5">{detail.title}</Typography>
              <Stack direction="row" sx={{ gap: 1 }}>
                <Status value={detail.status} />
                <Level value={detail.required_level} />
              </Stack>
              <Typography>匹配码：{detail.binding_code}</Typography>
              <Typography>操作：{detail.action}</Typography>
              <Typography>应用：{detail.application}</Typography>
              <Typography color="text.secondary">
                {time(detail.created_at)} — {time(detail.expires_at)}
              </Typography>
              <Box
                component="pre"
                sx={{
                  whiteSpace: "pre-wrap",
                  overflowWrap: "anywhere",
                  bgcolor: "#f5f7f8",
                  p: 2,
                  borderRadius: 2,
                  fontSize: 12,
                }}
              >
                {JSON.stringify(detail.context, null, 2)}
              </Box>
            </>
          )}
        </FormDialog>
      )}
    </>
  );
}
function Devices({ onBind, notify }: { onBind: () => void; notify: Notify }) {
  const client = useQueryClient();
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Row | null>(null);
  const q = useQuery({
    queryKey: ["devices", page],
    queryFn: () => api<Page>("/devices?page=" + page),
  });
  return (
    <>
      <Heading
        title="认证设备"
        description="每台设备持有独立密钥。系统密码与生物认证使用独立的认证密钥。"
        action={
          <Button
            variant="contained"
            startIcon={<AddOutlined />}
            onClick={onBind}
          >
            绑定新设备
          </Button>
        }
      />
      <Section title="已登记设备">
        {q.isPending ? (
          <Loading />
        ) : q.error ? (
          <Failure error={q.error} />
        ) : (
          <>
            <Records
              rows={q.data?.items || []}
              columns={[
                {
                  label: "设备",
                  render: (r) => (
                    <Box>
                      <Typography sx={{ fontWeight: 600 }}>{r.name}</Typography>
                      <Typography variant="caption" color="text.secondary">
                        {r.user}
                      </Typography>
                    </Box>
                  ),
                },
                {
                  label: "可用等级",
                  render: (r) => (
                    <Stack sx={{ gap: 0.7, alignItems: "flex-start" }}>
                      {(
                        r.authentication_levels || [{ capability: "approval" }]
                      ).map((key: Row) => (
                        <Level
                          key={key.capability}
                          value={
                            key.capability === "biometric"
                              ? "bio"
                              : key.capability === "password"
                                ? "password"
                                : "confirm"
                          }
                        />
                      ))}
                    </Stack>
                  ),
                },
                {
                  label: "状态",
                  render: (r) => (
                    <Chip
                      size="small"
                      label={r.enabled ? "已启用" : "已撤销"}
                      color={r.enabled ? "success" : "default"}
                      variant="outlined"
                    />
                  ),
                },
                { label: "凭据有效期", render: (r) => time(r.expires_at) },
                {
                  label: "",
                  render: (r) =>
                    r.enabled && (
                      <Button color="error" onClick={() => setSelected(r)}>
                        撤销设备
                      </Button>
                    ),
                },
              ]}
            />
            <Pager total={q.data?.total || 0} page={page} onChange={setPage} />
          </>
        )}
      </Section>
      <Alert severity="info">
        升级前只登记确认密钥的设备仍可处理确认级请求。需要密码级或生物级时，请撤销旧登记并重新扫码绑定。
      </Alert>
      <FormDialog
        open={Boolean(selected)}
        title="撤销认证设备"
        description={`撤销 ${selected?.name || ""} 后，该设备无法再签署或消费授权。`}
        onClose={() => setSelected(null)}
        submit="确认撤销"
        onSubmit={async (form) => {
          await api("/devices/" + selected!.id + "/revoke", "POST", {
            password: value(form, "password"),
          });
          await client.invalidateQueries();
          notify("设备已撤销");
        }}
      >
        <Password />
      </FormDialog>
    </>
  );
}
function BindDialog({
  open,
  user,
  onClose,
  onResult,
}: {
  open: boolean;
  user: User;
  onClose: () => void;
  onResult: (data: Row) => void;
}) {
  const users = useQuery({
    queryKey: ["user-options"],
    queryFn: () => api("/user-options"),
    enabled: open && user.role === "admin",
  });
  const apiURL = new URL(apiBaseURL);
  const emulator =
    apiURL.protocol === "http:" &&
    ["localhost", "127.0.0.1"].includes(apiURL.hostname);
  return (
    <FormDialog
      open={open}
      title="绑定 Android 认证设备"
      description="生成一次性二维码，在对应用户自己的 Android 中扫码注册。"
      submit="生成绑定信息"
      onClose={onClose}
      onSubmit={async (form) => {
        onResult(
          await api("/enrollments", "POST", {
            password: value(form, "password"),
            subject_id: value(form, "subject_id") || undefined,
            emulator: value(form, "emulator") === "true",
          }),
        );
      }}
    >
      {user.role === "admin" && (
        <TextField
          select
          label="绑定到用户"
          name="subject_id"
          defaultValue={user.subject_id}
        >
          {(
            users.data?.items || [
              {
                id: user.subject_id,
                username: user.username,
                display_name: user.display_name,
              },
            ]
          ).map((row: Row) => (
            <MenuItem key={row.id} value={row.id}>
              {row.display_name} (@{row.username})
            </MenuItem>
          ))}
        </TextField>
      )}
      {emulator && (
        <TextField select label="认证设备" name="emulator" defaultValue="true">
          <MenuItem value="true">本机 Android 模拟器</MenuItem>
          <MenuItem value="false">Android 真机</MenuItem>
        </TextField>
      )}
      <Alert severity="info">
        Android 会根据系统设置登记确认、密码及生物认证能力，私钥保留在设备
        Keystore。
      </Alert>
      <Password />
    </FormDialog>
  );
}
function EnrollmentDialog({
  data,
  onClose,
}: {
  data: Row;
  onClose: () => void;
}) {
  const [remaining, setRemaining] = useState(0);
  useEffect(() => {
    const update = () =>
      setRemaining(
        Math.max(
          0,
          Math.floor((Date.parse(data.expires_at) - Date.now()) / 1000),
        ),
      );
    update();
    const timer = setInterval(update, 1000);
    return () => clearInterval(timer);
  }, [data]);
  function download() {
    const { qr_code, qr_error, ...bundle } = data;
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(bundle, null, 2)], { type: "application/json" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = "anyauth-android-enrollment.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 500);
  }
  return (
    <FormDialog
      open
      title="在 Android 上完成绑定"
      description={`正在绑定用户 @${data.username}。一次性注册令牌使用后失效，请勿交给其他用户。`}
      onClose={onClose}
      submit="完成"
      onSubmit={async () => {}}
    >
      {remaining > 0 && data.qr_code ? (
        <Box sx={{ textAlign: "center" }}>
          <Box
            component="img"
            src={data.qr_code}
            alt="Android 设备注册二维码"
            sx={{
              width: "100%",
              maxWidth: 340,
              height: "auto",
              imageRendering: "pixelated",
              bgcolor: "white",
            }}
          />
          <Typography color="text.secondary">
            Android 点击“扫描 Web 注册二维码”
          </Typography>
        </Box>
      ) : (
        <Alert severity="warning">
          {remaining ? data.qr_error : "二维码已过期，请关闭后重新生成。"}
        </Alert>
      )}
      <Typography color="primary">
        剩余 {Math.floor(remaining / 60)} 分 {remaining % 60} 秒
      </Typography>
      <Button onClick={download}>下载绑定信息</Button>
      <SecretField label="服务地址" value={data.server_url} />
      <SecretField label="Issuer" value={data.issuer} />
      <SecretField
        label="可信公钥 JSON"
        value={JSON.stringify(data.trusted_keys, null, 2)}
      />
      <SecretField label="注册令牌" value={data.enrollment_token} />
    </FormDialog>
  );
}
