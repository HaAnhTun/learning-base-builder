import { SQSClient, ReceiveMessageCommand, DeleteMessageCommand } from '@aws-sdk/client-sqs'

const MAX_ATTEMPTS = 5
const BASE_DELAY_MS = 200

export type Handler = (body: string) => Promise<void>

/** Delay before attempt n (1-based): exponential, capped at 5 seconds. */
export function backoff(attempt: number): number {
  return Math.min(BASE_DELAY_MS * 2 ** (attempt - 1), 5000)
}

export async function runOnce(handler: Handler, body: string): Promise<boolean> {
  for (let attempt = 1; attempt <= MAX_ATTEMPTS; attempt++) {
    try {
      await handler(body)
      return true
    } catch {
      if (attempt === MAX_ATTEMPTS) return false
      await new Promise((r) => setTimeout(r, backoff(attempt)))
    }
  }
  return false
}

export async function poll(client: SQSClient, queueUrl: string, handler: Handler): Promise<void> {
  const res = await client.send(new ReceiveMessageCommand({ QueueUrl: queueUrl, MaxNumberOfMessages: 10, WaitTimeSeconds: 20 }))
  for (const m of res.Messages ?? []) {
    const ok = await runOnce(handler, m.Body ?? '')
    if (ok) await client.send(new DeleteMessageCommand({ QueueUrl: queueUrl, ReceiptHandle: m.ReceiptHandle }))
  }
}
