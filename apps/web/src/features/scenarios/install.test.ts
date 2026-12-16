import { describe, expect, it } from 'vitest';
import { installStatusLabel, installStatusTone } from './install';

describe('scenario install status', () => {
  it('labels each install state', () => {
    expect(installStatusLabel({ status: 'ready' })).toBe('Ready');
    expect(installStatusLabel({ status: 'available' })).toBe('Not installed');
    expect(installStatusLabel({ status: 'update_available' })).toBe('Update available');
    expect(installStatusLabel({ status: 'needs_templates' })).toBe('Templates missing');
    expect(installStatusLabel({ status: 'needs_baselines' })).toBe('Baselines missing');
  });

  it('maps states to tones', () => {
    expect(installStatusTone({ status: 'ready' })).toBe('text-success');
    expect(installStatusTone({ status: 'available' })).toBe('text-muted-foreground');
    expect(installStatusTone({ status: 'needs_baselines' })).toBe('text-warning');
  });
});
