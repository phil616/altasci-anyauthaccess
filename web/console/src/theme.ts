import { createTheme } from "@mui/material/styles";

export const theme = createTheme({
  palette: {
    primary: { main: "#244fc4" },
    secondary: { main: "#426792" },
    background: { default: "#f5f7fb", paper: "#ffffff" },
    text: { primary: "#18243a", secondary: "#59677f" },
  },
  shape: { borderRadius: 12 },
  typography: {
    fontFamily:
      'Inter, "Noto Sans CJK SC", "Microsoft YaHei", system-ui, sans-serif',
    h4: { fontWeight: 750, letterSpacing: "-.035em" },
    h5: { fontWeight: 700 },
    h6: { fontWeight: 700 },
    button: { textTransform: "none", fontWeight: 600 },
  },
  components: {
    MuiButton: { defaultProps: { disableElevation: true } },
    MuiCard: {
      defaultProps: { variant: "outlined" },
      styleOverrides: {
        root: { borderColor: "#e2e9e6", boxShadow: "0 4px 20px #173c2a03" },
      },
    },
    MuiTextField: { defaultProps: { size: "small", fullWidth: true } },
    MuiTableCell: {
      styleOverrides: {
        head: {
          color: "#64776f",
          backgroundColor: "#f8faf9",
          fontSize: 12,
          fontWeight: 600,
        },
        body: { borderColor: "#eef2ef" },
      },
    },
    MuiDialog: { defaultProps: { fullWidth: true, maxWidth: "sm" } },
  },
});
