import { useState, type FormEvent } from "react";
import {
  Alert,
  Box,
  Button,
  CardContent,
  Stack,
  Typography,
} from "@mui/material";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, time, type Session, type User } from "./api";
import {
  Failure,
  FormDialog,
  Heading,
  Loading,
  Password,
  Records,
  Section,
} from "./components";
export function Security({
  user,
  onSession,
  notify,
}: {
  user: User;
  onSession: (data: Session) => void;
  notify: (message: string) => void;
}) {
  const client = useQueryClient();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [revoke, setRevoke] = useState(false);
  const sessions = useQuery({
    queryKey: ["sessions"],
    queryFn: () => api("/sessions"),
  });
  async function change(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const element = event.currentTarget;
    const form = new FormData(element);
    if (form.get("new_password") !== form.get("confirm_password")) {
      setError("两次输入的新密码不一致");
      return;
    }
    setError("");
    setBusy(true);
    try {
      onSession(
        await api<Session>("/auth/password", "POST", {
          current_password: form.get("current_password"),
          new_password: form.get("new_password"),
        }),
      );
      element.reset();
      notify("密码已更新，其他浏览器会话已撤销");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Heading
        title="账户安全"
        description="管理 Web 密码与浏览器会话。手机的系统密码和生物数据不会上传到 AnyAuth。"
      />
      <Box
        sx={[
          { gridTemplateColumns: { xs: "1fr", lg: "1fr 1fr" } },
          { display: "grid", gap: 3, alignItems: "start" },
        ]}
      >
        <Box>
          <Section title="账户信息">
            <CardContent>
              <Typography variant="h5">{user.display_name}</Typography>
              <Typography color="text.secondary" sx={{ mt: 1 }}>
                @{user.username} ·{" "}
                {user.role === "admin" ? "管理员" : "普通用户"}
              </Typography>
              <Typography
                variant="body2"
                sx={{ overflowWrap: "anywhere", mt: 2 }}
              >
                主体 ID：{user.subject_id}
              </Typography>
              <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                密码修改于 {time(user.password_changed_at)}
              </Typography>
            </CardContent>
          </Section>
          <Section title="修改登录密码">
            <Stack component="form" onSubmit={change} sx={{ p: 3, gap: 2 }}>
              {error && <Alert severity="error">{error}</Alert>}
              <Password label="当前账户密码" name="current_password" />
              <Password label="新的账户密码" name="new_password" newPassword />
              <Password
                label="再次输入新密码"
                name="confirm_password"
                newPassword
              />
              <Button variant="contained" type="submit" disabled={busy}>
                更新密码
              </Button>
            </Stack>
          </Section>
        </Box>
        <Section
          title="浏览器登录会话"
          action={<Button onClick={() => setRevoke(true)}>退出其他会话</Button>}
        >
          {sessions.isPending ? (
            <Loading />
          ) : sessions.error ? (
            <Failure error={sessions.error} />
          ) : (
            <Records
              rows={sessions.data?.items || []}
              columns={[
                {
                  label: "浏览器",
                  render: (r) => (
                    <Box>
                      <Typography sx={{ fontWeight: 600 }}>
                        {r.current ? "当前浏览器" : "其他浏览器"}
                      </Typography>
                      <Typography
                        variant="caption"
                        color="text.secondary"
                        sx={{ wordBreak: "break-word" }}
                      >
                        {r.user_agent || "未知浏览器"}
                      </Typography>
                    </Box>
                  ),
                },
                { label: "最近活跃", render: (r) => time(r.last_seen_at) },
              ]}
            />
          )}
        </Section>
      </Box>
      <FormDialog
        open={revoke}
        title="退出其他会话"
        description="当前浏览器保留登录，其他浏览器会话将被撤销。"
        onClose={() => setRevoke(false)}
        onSubmit={async (form) => {
          await api("/sessions/revoke-others", "POST", {
            password: String(form.get("password")),
          });
          await client.invalidateQueries({ queryKey: ["sessions"] });
          notify("其他会话已退出");
        }}
      >
        <Password />
      </FormDialog>
    </>
  );
}
