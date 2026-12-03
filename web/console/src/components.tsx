import {
  useEffect,
  useId,
  useState,
  type ReactNode,
  type FormEvent,
} from "react";
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Pagination,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Typography,
} from "@mui/material";
import FingerprintIcon from "@mui/icons-material/Fingerprint";
import LockOutlinedIcon from "@mui/icons-material/LockOutlined";
import TouchAppOutlinedIcon from "@mui/icons-material/TouchAppOutlined";
import { levelNames, type Row } from "./api";
export function Heading({
  title,
  description,
  action,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <Stack
      direction={{ xs: "column", sm: "row" }}
      sx={{
        justifyContent: "space-between",
        alignItems: { xs: "stretch", sm: "center" },
        gap: 2,
        mb: 3,
      }}
    >
      <Box>
        <Typography variant="h4" component="h1">
          {title}
        </Typography>
        <Typography color="text.secondary" sx={{ mt: 1 }}>
          {description}
        </Typography>
      </Box>
      {action}
    </Stack>
  );
}
export function Section({
  title,
  children,
  action,
}: {
  title: string;
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <Card sx={{ mb: 3 }}>
      <Stack
        direction="row"
        sx={{
          justifyContent: "space-between",
          alignItems: "center",
          px: 3,
          py: 2,
          borderBottom: "1px solid #edf1ee",
        }}
      >
        <Typography variant="h6" component="h2">
          {title}
        </Typography>
        {action}
      </Stack>
      {children}
    </Card>
  );
}
export function Loading() {
  return (
    <Box sx={{ display: "flex", justifyContent: "center", p: 6 }}>
      <CircularProgress aria-label="正在加载" />
    </Box>
  );
}
export function Failure({
  error,
  retry,
}: {
  error: unknown;
  retry?: () => void;
}) {
  return (
    <Alert
      severity="error"
      action={retry && <Button onClick={retry}>重试</Button>}
    >
      {error instanceof Error ? error.message : "读取失败，请重试"}
    </Alert>
  );
}
export function Empty({ text = "暂无记录" }: { text?: string }) {
  return (
    <Typography color="text.secondary" sx={{ textAlign: "center", p: 5 }}>
      {text}
    </Typography>
  );
}
const statusNames: Record<string, string> = {
  pending: "待审批",
  approved: "已批准",
  denied: "已拒绝",
  expired: "已过期",
  cancelled: "已取消",
  consumed: "已消费",
  done: "已完成",
};
export function Status({ value }: { value: string }) {
  return (
    <Chip
      size="small"
      label={statusNames[value] || value}
      color={
        ["approved", "consumed", "done"].includes(value)
          ? "success"
          : value === "pending"
            ? "warning"
            : value === "denied"
              ? "error"
              : "default"
      }
      variant="outlined"
    />
  );
}
export function Level({ value = "confirm" }: { value?: string }) {
  return (
    <Chip
      size="small"
      icon={
        value === "bio" ? (
          <FingerprintIcon />
        ) : value === "password" ? (
          <LockOutlinedIcon />
        ) : (
          <TouchAppOutlinedIcon />
        )
      }
      label={levelNames[value] || value}
      color={value === "bio" ? "primary" : "default"}
      variant="outlined"
    />
  );
}
export function Records({
  rows,
  columns,
}: {
  rows: Row[];
  columns: {
    label: string;
    render: (row: Row) => ReactNode;
  }[];
}) {
  return rows.length ? (
    <TableContainer>
      <Typography
        variant="caption"
        color="text.secondary"
        sx={{ display: { xs: "block", md: "none" }, px: 3, py: 1 }}
      >
        左右滑动查看完整表格
      </Typography>
      <Table size="medium" sx={{ minWidth: 680 }}>
        <TableHead>
          <TableRow>
            {columns.map((column, i) => (
              <TableCell key={i}>{column.label}</TableCell>
            ))}
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map((row, index) => (
            <TableRow key={row.id || index} hover>
              {columns.map((column, i) => (
                <TableCell key={i}>{column.render(row)}</TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  ) : (
    <Empty />
  );
}
export function Pager({
  total,
  page,
  onChange,
}: {
  total: number;
  page: number;
  onChange: (page: number) => void;
}) {
  return total > 20 ? (
    <Stack sx={{ alignItems: "flex-end", p: 2 }}>
      <Pagination
        count={Math.ceil(total / 20)}
        page={page}
        onChange={(_, value) => onChange(value)}
      />
    </Stack>
  ) : null;
}
export function Password({
  label = "确认账户密码",
  name = "password",
  newPassword = false,
}: {
  label?: string;
  name?: string;
  newPassword?: boolean;
}) {
  return (
    <TextField
      label={label}
      name={name}
      type="password"
      required
      autoComplete={newPassword ? "new-password" : "current-password"}
      slotProps={{
        htmlInput: { maxLength: 128, minLength: newPassword ? 15 : undefined },
      }}
    />
  );
}
export function FormDialog({
  open,
  title,
  description,
  children,
  submit = "确认操作",
  onClose,
  onSubmit,
}: {
  open: boolean;
  title: string;
  description?: string;
  children: ReactNode;
  submit?: string;
  onClose: () => void;
  onSubmit: (form: FormData) => Promise<void>;
}) {
  const id = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (open) setError("");
  }, [open]);
  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      await onSubmit(form);
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog open={open} onClose={() => !busy && onClose()} aria-labelledby={id}>
      <Box component="form" onSubmit={send}>
        <DialogTitle id={id}>{title}</DialogTitle>
        <DialogContent>
          <Stack sx={{ gap: 2, pt: 1 }}>
            {description && (
              <Typography color="text.secondary">{description}</Typography>
            )}
            {error && <Alert severity="error">{error}</Alert>}
            {children}
          </Stack>
        </DialogContent>
        <DialogActions sx={{ p: 3, pt: 1 }}>
          <Button onClick={onClose} disabled={busy}>
            取消
          </Button>
          <Button variant="contained" type="submit" disabled={busy}>
            {busy ? "处理中…" : submit}
          </Button>
        </DialogActions>
      </Box>
    </Dialog>
  );
}
export function SecretField({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <TextField
      label={label}
      value={value}
      multiline
      maxRows={6}
      slotProps={{ input: { readOnly: true } }}
    />
  );
}
