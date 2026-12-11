/**
 * Mapping between the contract `Ack` (`$defs/Ack`) and the plugin-side `CommandAck`.
 *
 * The ACK shape is owned by the contract; this module only projects it for the UI and
 * never invents a status the Worker did not write. `pending` is the single plugin-local
 * status and means "no ACK file yet".
 */

import { CONTRACT_VERSION } from '../contracts/types';
import type { Ack, Command } from '../contracts/types';
import type { CommandAck } from './types';

export function toCommandAck(ack: Ack, idempotencyKey: string, replayed: boolean): CommandAck {
  const payload = (ack.payload ?? null) as { jobId?: unknown; reason?: unknown } | null;
  const jobId = typeof payload?.jobId === 'string' ? payload.jobId : null;
  const payloadReason = typeof payload?.reason === 'string' ? payload.reason : null;
  const error = ack.error ?? null;
  return {
    requestId: ack.requestId,
    correlationId: ack.correlationId ?? null,
    idempotencyKey,
    status: ack.status,
    jobId,
    reason: error?.code ?? payloadReason,
    occurredAt: ack.occurredAt,
    duplicate: ack.duplicate === true,
    replayed,
    error,
  };
}

export function pendingAck(
  command: Command,
  idempotencyKey: string,
  occurredAt: string,
  replayed: boolean,
): CommandAck {
  return {
    requestId: command.requestId,
    correlationId: command.correlationId ?? null,
    idempotencyKey,
    status: 'pending',
    jobId: null,
    reason: null,
    occurredAt,
    duplicate: false,
    replayed,
    error: null,
  };
}

/** Build a contract-shaped ACK (used by the fake Worker and by tests). */
export function buildAck(input: {
  requestId: string;
  correlationId: string;
  producer: string;
  occurredAt: string;
  status: Ack['status'];
  duplicate?: boolean;
  payload?: Record<string, unknown> | null;
  error?: Ack['error'];
}): Ack {
  return {
    contractVersion: CONTRACT_VERSION,
    requestId: input.requestId,
    correlationId: input.correlationId,
    producer: input.producer,
    occurredAt: input.occurredAt,
    status: input.status,
    duplicate: input.duplicate ?? false,
    payload: input.payload ?? null,
    error: input.error ?? null,
  };
}
