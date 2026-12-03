import { useState } from "react";
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Chip,
  FormControlLabel,
  MenuItem,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, levelNames, time, type Page, type Row } from "./api";
import {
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
} from "./components";
type Props = {
  notify: (message: string) => void;
};
const field = (data: FormData, name: string) => String(data.get(name) || "");
export function Users({ notify }: Props) {
  const client = useQueryClient();
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [dialog, setDialog] = useState<{
    kind: string;
    row?: Row;
  } | null>(null);
  const list = useQuery({
    queryKey: ["users", page, query],
    queryFn: () =>
      api<Page>(`/users?page=${page}&q=${encodeURIComponent(query)}`),
  });
  async function submit(form: FormData) {
    const kind = dialog!.kind,
      row = dialog!.row;
    const password = field(form, "password");
    if (kind === "create") {
      await api("/users", "POST", {
        username: field(form, "username"),
        display_name: field(form, "display_name"),
        temporary_password: field(form, "temporary_password"),
        password,
      });
    } else if (kind === "state") {
      await api(`/users/${row!.id}/state`, "POST", {
        enabled: !row!.enabled,
        password,
      });
    } else {
      await api(
        `/users/${row!.id}/${kind === "account" ? "account" : "password"}`,
        "POST",
        { temporary_password: field(form, "temporary_password"), password },
      );
    }
    await client.invalidateQueries({ queryKey: ["users"] });
    notify("用户设置已保存");
  }
  return (
    <>
      <Heading
        title="用户管理"
        description="管理员开户、管理账户状态与设备归属。"
        action={
          <Button
            variant="contained"
            onClick={() => setDialog({ kind: "create" })}
          >
            创建用户
          </Button>
        }
      />
      <Section
        title="平台用户"
        action={
          <Box
            component="form"
            onSubmit={(event) => {
              event.preventDefault();
              setQuery(search);
              setPage(1);
            }}
            sx={{ display: "flex", gap: 1 }}
          >
            <TextField
              label="搜索用户"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
            <Button type="submit">搜索</Button>
          </Box>
        }
      >
        {list.isPending ? (
          <Loading />
        ) : list.error ? (
          <Failure error={list.error} />
        ) : (
          <>
            <Records
              rows={list.data?.items || []}
              columns={[
                {
                  label: "用户",
                  render: (r) => (
                    <Box>
                      <Typography sx={{ fontWeight: 600 }}>
                        {r.display_name}
                      </Typography>
                      <Typography variant="caption" color="text.secondary">
                        @{r.username}
                      </Typography>
                    </Box>
                  ),
                },
                {
                  label: "账户",
                  render: (r) => (
                    <Chip
                      size="small"
                      variant="outlined"
                      label={
                        r.role === "admin"
                          ? "管理员"
                          : r.role
                            ? "普通用户"
                            : "未开通 Web"
                      }
                    />
                  ),
                },
                { label: "设备", render: (r) => r.device_count },
                {
                  label: "状态",
                  render: (r) => (
                    <Chip
                      size="small"
                      color={r.enabled ? "success" : "default"}
                      variant="outlined"
                      label={r.enabled ? "已启用" : "已停用"}
                    />
                  ),
                },
                {
                  label: "操作",
                  render: (r) =>
                    r.role !== "admin" && (
                      <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }}>
                        <Button
                          onClick={() =>
                            setDialog({
                              kind: r.role ? "password" : "account",
                              row: r,
                            })
                          }
                        >
                          {r.role ? "重置密码" : "开通 Web"}
                        </Button>
                        <Button
                          color={r.enabled ? "error" : "primary"}
                          onClick={() => setDialog({ kind: "state", row: r })}
                        >
                          {r.enabled ? "停用" : "启用"}
                        </Button>
                      </Stack>
                    ),
                },
              ]}
            />
            <Pager
              total={list.data?.total || 0}
              page={page}
              onChange={setPage}
            />
          </>
        )}
      </Section>
      {dialog && (
        <FormDialog
          open
          title={
            dialog.kind === "create"
              ? "创建个人用户"
              : dialog.kind === "state"
                ? "更新用户状态"
                : dialog.kind === "account"
                  ? "开通网页登录"
                  : "重置用户密码"
          }
          description={
            dialog.kind === "create"
              ? "用户首次登录时需设置自己的个人密码。"
              : `用户 @${dialog.row?.username}`
          }
          submit={dialog.kind === "create" ? "创建用户" : "保存设置"}
          onClose={() => setDialog(null)}
          onSubmit={submit}
        >
          {dialog.kind === "create" && (
            <>
              <TextField
                label="用户名"
                name="username"
                required
                slotProps={{
                  htmlInput: {
                    minLength: 3,
                    maxLength: 64,
                    pattern: "[a-z0-9][a-z0-9_.-]{2,63}",
                  },
                }}
              />
              <TextField
                label="显示名称"
                name="display_name"
                required
                slotProps={{ htmlInput: { maxLength: 100 } }}
              />
            </>
          )}
          {dialog.kind !== "state" && (
            <Password
              label={dialog.kind === "create" ? "初始密码" : "用户初始密码"}
              name="temporary_password"
              newPassword
            />
          )}
          {dialog.kind === "state" && (
            <Alert severity="warning">
              {dialog.row?.enabled
                ? "停用后将撤销该用户的 Web 会话，并阻止其设备继续处理请求。"
                : "启用不会恢复先前被撤销的会话。"}
            </Alert>
          )}
          <Password label="你的管理员密码" />
        </FormDialog>
      )}
    </>
  );
}
export function Applications({ notify }: Props) {
  const client = useQueryClient();
  const [page, setPage] = useState(1);
  const [editor, setEditor] = useState<Row | null>(null);
  const [operation, setOperation] = useState<{
    kind: string;
    row: Row;
  } | null>(null);
  const [secret, setSecret] = useState<Row | null>(null);
  const list = useQuery({
    queryKey: ["applications", page],
    queryFn: () => api<Page>("/applications?page=" + page),
  });
  return (
    <>
      <Heading
        title="接入应用"
        description="授权明确的用户、操作和最低认证等级。业务系统通过应用 ID 与 Token 接入。"
        action={
          <Button variant="contained" onClick={() => setEditor({})}>
            接入新应用
          </Button>
        }
      />
      <Section title="业务应用">
        {list.isPending ? (
          <Loading />
        ) : list.error ? (
          <Failure error={list.error} />
        ) : (
          <>
            <Records
              rows={list.data?.items || []}
              columns={[
                {
                  label: "应用",
                  render: (r) => (
                    <Box>
                      <Typography sx={{ fontWeight: 600 }}>{r.name}</Typography>
                      <Typography variant="caption" color="text.secondary">
                        {r.id.slice(0, 8)}
                      </Typography>
                    </Box>
                  ),
                },
                {
                  label: "操作与最低等级",
                  render: (r) => (
                    <Stack sx={{ gap: 1 }}>
                      {r.actions.map((action: string) => (
                        <Stack
                          direction="row"
                          key={action}
                          sx={{ gap: 1, alignItems: "center" }}
                        >
                          <Typography variant="body2" component="code">
                            {action}
                          </Typography>
                          <Level
                            value={r.action_requirements?.[action] || "confirm"}
                          />
                        </Stack>
                      ))}
                    </Stack>
                  ),
                },
                {
                  label: "授权用户",
                  render: (r) => `${r.subject_ids.length} 位`,
                },
                {
                  label: "状态",
                  render: (r) => (
                    <Box>
                      <Chip
                        size="small"
                        label={r.enabled ? "已启用" : "已停用"}
                        variant="outlined"
                      />
                      <Typography variant="caption" sx={{ display: "block" }}>
                        到期 {time(r.expires_at)}
                      </Typography>
                    </Box>
                  ),
                },
                {
                  label: "操作",
                  render: (r) => (
                    <Stack direction="row" sx={{ flexWrap: "wrap" }}>
                      <Button onClick={() => setEditor(r)}>权限</Button>
                      {r.enabled && (
                        <>
                          <Button
                            onClick={() =>
                              setOperation({ kind: "rotate", row: r })
                            }
                          >
                            换钥
                          </Button>
                          <Button
                            color="error"
                            onClick={() =>
                              setOperation({ kind: "disable", row: r })
                            }
                          >
                            停用
                          </Button>
                        </>
                      )}
                    </Stack>
                  ),
                },
              ]}
            />
            <Pager
              total={list.data?.total || 0}
              page={page}
              onChange={setPage}
            />
          </>
        )}
      </Section>
      <Alert severity="info">
        例如将 note.delete 的最低等级设为生物级，调用方必须请求
        req=bio。服务端会拒绝确认级或密码级降级；审批后提高策略也会使旧授权无法消费。
      </Alert>
      {editor && (
        <ApplicationEditor
          row={editor}
          onClose={() => setEditor(null)}
          onSaved={async (data) => {
            await client.invalidateQueries({ queryKey: ["applications"] });
            if (data.client_token) setSecret(data);
            else notify("应用权限已更新");
          }}
        />
      )}
      {operation && (
        <FormDialog
          open
          title={operation.kind === "rotate" ? "轮换应用凭据" : "停用接入应用"}
          description={
            operation.kind === "rotate"
              ? "新 Token 仅展示一次，旧 Token 立即失效。"
              : "停用后业务应用将无法继续发起或消费授权。"
          }
          submit="确认操作"
          onClose={() => setOperation(null)}
          onSubmit={async (form) => {
            const data = await api(
              `/applications/${operation.row.id}/${operation.kind}`,
              "POST",
              { password: field(form, "password") },
            );
            await client.invalidateQueries({ queryKey: ["applications"] });
            if (data.client_token) setSecret(data);
            else notify("应用已停用");
          }}
        >
          <Password />
        </FormDialog>
      )}
      {secret && (
        <FormDialog
          open
          title="安全保存应用凭据"
          description="Client Token 仅在本窗口展示，只交给对应业务后端。"
          onClose={() => setSecret(null)}
          submit="完成"
          onSubmit={async () => {}}
        >
          <SecretField label="应用名称" value={secret.name} />
          <SecretField label="Client ID" value={secret.id} />
          <SecretField label="Client Token" value={secret.client_token} />
          <Typography color="text.secondary">
            有效期至 {time(secret.expires_at)}
          </Typography>
        </FormDialog>
      )}
    </>
  );
}
function ApplicationEditor({
  row,
  onClose,
  onSaved,
}: {
  row: Row;
  onClose: () => void;
  onSaved: (row: Row) => Promise<void>;
}) {
  const [text, setText] = useState((row.actions || []).join("\n"));
  const users = useQuery({
    queryKey: ["user-options"],
    queryFn: () => api("/user-options"),
  });
  const actions = [
    ...new Set<string>(
      text
        .split("\n")
        .map((action: string) => action.trim())
        .filter(Boolean),
    ),
  ];
  return (
    <FormDialog
      open
      title={row.id ? "编辑应用权限" : "接入新应用"}
      description="为每个操作设置最低等级。策略只能提高操作所需的认证要求。"
      submit={row.id ? "保存权限" : "创建应用"}
      onClose={onClose}
      onSubmit={async (form) => {
        const requirements = Object.fromEntries(
          actions.map((action) => [
            action,
            field(form, "req:" + action) || "confirm",
          ]),
        );
        const data = await api(
          "/applications" + (row.id ? "/" + row.id : ""),
          row.id ? "PUT" : "POST",
          {
            name: field(form, "name"),
            actions,
            action_requirements: requirements,
            subject_ids: form.getAll("subject_ids"),
            password: field(form, "password"),
          },
        );
        await onSaved(data);
      }}
    >
      <TextField
        label="应用名称"
        name="name"
        required
        defaultValue={row.name || ""}
        slotProps={{ htmlInput: { maxLength: 100 } }}
      />
      <TextField
        label="允许的操作标识"
        multiline
        minRows={3}
        value={text}
        onChange={(event) => setText(event.target.value)}
        required
        helperText="每行一个，例如 note.delete"
      />
      {actions.map((action) => (
        <Stack
          direction="row"
          key={action}
          sx={{ alignItems: "center", gap: 2 }}
        >
          <Typography
            variant="body2"
            sx={{ flex: 1, overflowWrap: "anywhere" }}
          >
            {action}
          </Typography>
          <TextField
            select
            label="最低认证等级"
            name={"req:" + action}
            defaultValue={row.action_requirements?.[action] || "confirm"}
            sx={{ width: 150, flexShrink: 0 }}
          >
            {Object.entries(levelNames).map(([level, label]) => (
              <MenuItem key={level} value={level}>
                {label}
              </MenuItem>
            ))}
          </TextField>
        </Stack>
      ))}
      <Typography variant="subtitle2">授权用户</Typography>
      <Box sx={{ maxHeight: 220, overflow: "auto" }}>
        {users.isPending ? (
          <Loading />
        ) : users.error ? (
          <Failure error={users.error} />
        ) : (
          users.data?.items.map((user: Row) => (
            <FormControlLabel
              key={user.id}
              control={
                <Checkbox
                  name="subject_ids"
                  value={user.id}
                  defaultChecked={row.subject_ids?.includes(user.id) || false}
                />
              }
              label={`${user.display_name} (@${user.username})`}
            />
          ))
        )}
      </Box>
      <Password label="你的管理员密码" />
    </FormDialog>
  );
}
export function Audit() {
  const [page, setPage] = useState(1);
  const [detail, setDetail] = useState<Row | null>(null);
  const q = useQuery({
    queryKey: ["audit", page],
    queryFn: () => api<Page>("/audit?page=" + page),
  });
  return (
    <>
      <Heading
        title="审计日志"
        description="检索账户、设备、应用策略和授权操作的真实事件。"
      />
      <Section title="事件记录">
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
                  label: "事件",
                  render: (r) => (
                    <Typography component="code" variant="body2">
                      {r.event}
                    </Typography>
                  ),
                },
                {
                  label: "操作者",
                  render: (r) => (
                    <Box>
                      {r.actor_type}
                      <Typography
                        variant="caption"
                        color="text.secondary"
                        sx={{ display: "block" }}
                      >
                        {r.actor_id || "system"}
                      </Typography>
                    </Box>
                  ),
                },
                { label: "时间", render: (r) => time(r.created_at) },
                {
                  label: "",
                  render: (r) => (
                    <Button onClick={() => setDetail(r)}>详情</Button>
                  ),
                },
              ]}
            />
            <Pager total={q.data?.total || 0} page={page} onChange={setPage} />
          </>
        )}
      </Section>
      {detail && (
        <FormDialog
          open
          title="审计事件详情"
          onClose={() => setDetail(null)}
          onSubmit={async () => {}}
          submit="关闭"
        >
          <Typography>{detail.event}</Typography>
          <Typography>{time(detail.created_at)}</Typography>
          <SecretField label="关联请求" value={detail.request_id || "—"} />
          <Box
            component="pre"
            sx={{
              whiteSpace: "pre-wrap",
              overflowWrap: "anywhere",
              fontSize: 12,
            }}
          >
            {JSON.stringify(detail.details, null, 2)}
          </Box>
        </FormDialog>
      )}
    </>
  );
}
