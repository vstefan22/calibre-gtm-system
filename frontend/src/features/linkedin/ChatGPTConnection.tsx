import { Alert, Box, Button, Checkbox, FormControlLabel, Stack, Typography } from '@mui/material'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { messageFor, request } from '../../shared/http'
import { editorialQuery, useEditorialWrite } from './api'

type Connection = {
  connected: boolean
  enabled: boolean
  email: string
  origin: string
  models: Record<string, string>
}

const stages = [['mine', 'Research'], ['write', 'Writing'], ['review', 'Validation']]
export const chatGPTUsage = 'https://chatgpt.com/settings/usage'

export function ChatGPTConnection({surface = 'linkedin'}: {surface?: 'linkedin' | 'blog'}) {
  const [params] = useSearchParams()
  const result = params.get('chatgpt')
  const [confirmed, setConfirmed] = useState(false)
  const path = `chatgpt/?surface=${surface}`
  const query = useQuery(editorialQuery<Connection>(path))
  const update = useEditorialWrite()
  const connect = useMutation({
    mutationFn: () => request<{authorization_url: string}, {action: string; surface: string}>('/api/linkedin/chatgpt/', {
      method: 'POST', data: {action: 'connect', surface},
    }),
    onSuccess: response => window.location.assign(response.authorization_url),
  })
  const connection = query.data
  const canConnect = connection?.origin === window.location.origin
  return <Box component="details" open={result ? true : undefined}
    sx={{bgcolor: 'background.paper', border: 1, borderColor: 'divider', px: 2, py: 1.5}}>
    <Typography component="summary" sx={{cursor: 'pointer', fontWeight: 650}}>
      ChatGPT subscription {connection?.enabled ? `· Enabled for ${surface === 'blog' ? 'Blog' : 'LinkedIn Content'}` : connection?.connected ? '· Connected' : ''}
    </Typography>
    <Stack gap={1.5} sx={{mt: 1.5}}>
      {result === 'error' && <Alert severity="warning">ChatGPT sign-in could not finish. Try again and allow ChatGPT plan usage.</Alert>}
      {(connect.isError || update.isError || query.isError) && <Alert severity="error">
        {messageFor(connect.error ?? update.error ?? query.error, 'Could not load or update the ChatGPT connection.')}
      </Alert>}
      {connection && <>
        {!connection.connected && <Typography>Use your ChatGPT plan for research, writing and editorial validation on this computer.</Typography>}
        {connection.connected && <Typography>{connection.email ? `Connected as ${connection.email}.` : 'ChatGPT account connected.'}</Typography>}
        {connection.enabled ? <>
          <Typography>{stages.map(([id, label]) => `${label}: ${connection.models[id]}`).join(' · ')}</Typography>
          <Typography color="text.secondary">{surface === 'blog'
            ? 'Blog uses this connection for topic discovery, drafting and claim checks.'
            : 'LinkedIn Content uses this connection for new weekly runs.'} Keep ChatGPT app credits off.</Typography>
        </> : connection.connected && <>
          <Typography>In ChatGPT Settings → Usage, turn off credit use for connected apps and set this app’s weekly limit below 100% (for example 25%). If you use Business, have your workspace administrator disable credit access for your membership.</Typography>
          <Typography color="text.secondary">{surface === 'blog' ? 'Enabling lets Blog send selected materials to ChatGPT for editorial work.'
            : 'Enabling lets the worker prepare new LinkedIn weeks using relevant author materials.'}</Typography>
          <FormControlLabel control={<Checkbox checked={confirmed} onChange={event => setConfirmed(event.target.checked)}/>}
            label="I verified that Calibre GTM cannot use credits on this connection."/>
        </>}
        {!canConnect && <Alert severity="info" action={<Button href={`${connection.origin}/${surface}/`}>Open local preview</Button>}>
          Connect from the loopback preview address.
        </Alert>}
        <Stack direction="row" gap={1} flexWrap="wrap">
          {canConnect && <Button variant="contained" sx={{bgcolor: "#101010", color: "white", "&:hover": {bgcolor: "#303030"}}}
            disabled={connect.isPending || update.isPending}
            onClick={() => connect.mutate()}>{connection.connected ? 'Reconnect ChatGPT' : 'Continue with ChatGPT'}</Button>}
          {connection.connected && <>
            <Button component="a" href={chatGPTUsage} target="_blank" rel="noreferrer">Manage usage</Button>
            {connection.enabled ?
              <Button disabled={update.isPending} onClick={() => {
                setConfirmed(false)
                update.mutate({path: 'chatgpt/', data: {action: 'disable', surface}})
              }}>Pause generation</Button> :
              <Button variant="contained" disabled={!confirmed || update.isPending}
                onClick={() => update.mutate({path: 'chatgpt/', data: {action: 'enable', subscription_only: confirmed, surface}})}>
                Enable subscription usage
              </Button>}
            <Button disabled={update.isPending} onClick={() => {
              setConfirmed(false)
              update.mutate({path: 'chatgpt/', data: {action: 'disconnect', surface}})
            }}>Disconnect shared account</Button>
          </>}
        </Stack>
      </>}
    </Stack>
  </Box>
}
