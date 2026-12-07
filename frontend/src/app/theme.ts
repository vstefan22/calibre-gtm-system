import { createTheme } from '@mui/material/styles'

const colors = {
  canvas: '#f7f8f6', paper: '#fff', ink: '#1d2b37', muted: '#4a5d6d', line: '#d7dfe4',
  blue: '#204e79', wash: '#e9f0f7', held: '#774317', heldBg: '#f9eddb',
  ready: '#2a5841', readyBg: '#e6f1e9', table: '#eef2f5',
}

export const theme = createTheme({
  palette: {
    primary: { main: colors.blue },
    background: { default: colors.canvas, paper: colors.paper },
    text: { primary: colors.ink, secondary: colors.muted },
    divider: colors.line,
    warning: { main: colors.held, light: colors.heldBg },
    success: { main: colors.ready, light: colors.readyBg },
  },
  spacing: 8,
  shape: { borderRadius: 4 },
  typography: { fontFamily: 'system-ui, sans-serif', fontSize: 15 },
  components: {
    MuiCssBaseline: {
      styleOverrides: {
        ':root': Object.fromEntries(Object.entries(colors).map(([name, value]) => ['--' + name, value])),
        body: { fontSize: '15px', lineHeight: 1.5 },
      },
    },
    MuiButton: {
      defaultProps: { variant: 'contained', size: 'small', disableElevation: true },
      styleOverrides: { root: { textTransform: 'none', fontWeight: 620 } },
    },
    MuiTextField: { defaultProps: { size: 'small', variant: 'outlined' } },
    MuiTableCell: {
      styleOverrides: {
        root: { padding: '0.78rem 1rem', verticalAlign: 'top', borderColor: colors.line },
        head: { fontSize: '0.9rem', fontWeight: 650, color: colors.muted, background: colors.table },
      },
    },
  },
})
