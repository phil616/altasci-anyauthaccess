import { Box, Stack, Typography } from "@mui/material";

export function Brand({ inverse = false }: { inverse?: boolean }) {
  return (
    <Stack direction="row" spacing={1.5} sx={{ alignItems: "center" }}>
      <Box
        component="img"
        src={`${import.meta.env.BASE_URL}logo.svg`}
        alt=""
        width={44}
        height={44}
        sx={{ flexShrink: 0, p: 0.5, bgcolor: "#fff", borderRadius: 2 }}
      />
      <Typography
        variant="h5"
        component="span"
        sx={{ color: inverse ? "#fff" : "text.primary", fontWeight: 750 }}
      >
        AnyAuth
      </Typography>
    </Stack>
  );
}
