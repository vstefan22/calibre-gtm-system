export const editorialLabel = (value: string) => ({
  empty: 'Empty', drafting: 'Drafting', in_review: 'In review', changes_requested: 'Changes requested',
  ready: 'Ready', blocked: 'Blocked', note: 'Founder note', transcript: 'Transcript', case: 'Case material',
  public: 'Public source', asset: 'Asset', text: 'Text', image: 'Image', document: 'Document',
  mine: 'Topic Miner', write: 'Writer', review: 'Fact Checker and Editorial Reviewer', assemble: 'Week assembly',
  queued: 'Queued', waiting: 'Waiting for Friday', running: 'Running', retry: 'Retry pending',
  stopped: 'Stopped', failed: 'Failed', partial: 'Partial', complete: 'Complete',
}[value] ?? value.replaceAll('_', ' '))

export const dateLabel = (day: string, options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat('en-GB', {...options, timeZone: 'UTC'}).format(new Date(day + 'T12:00:00Z'))

export const cutoffLabel = (value: string) =>
  new Intl.DateTimeFormat('en-GB', {timeZone: 'Europe/Amsterdam', weekday: 'long', day: 'numeric',
    month: 'long', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}).format(new Date(value))
