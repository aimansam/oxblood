import { describe, expect, it } from 'vitest';
import type { Scenario } from '@/api/types';
import { attackPath, defaultDrillTitle, difficultyLabel, durationLabel, initials, machineSystem, networkName, networkRefs, pathSetup, scenarioBrief, scenarioVmLabel, searchText, summaryStats, templateRefs, vmLabel } from './helpers';

const scenario = {
  id: 1,
  name: 'file-breach',
  title: 'Enterprise File Breach',
  organization: 'Kumpulan Bintang Utara',
  spec: {
    spec: {
      assets: [
        { role: 'kali', vm_name: 'kali', template: 'tpl-kali', networks: ['red'] },
        { role: 'web', vm_name: 'web', count: 3, template: 'tpl-web', networks: ['dmz'] },
        { role: 'web', template: 'tpl-web' },
      ],
      networks: [{ name: 'red', cidr: '10.0.0.0/24', vlan_id: 230 }, { name: 'dmz' }],
      attack_path: [{ asset: 'kali', goal: 'Scan' }],
      objectives: { red: ['a'], blue: ['b', 'c'] },
      flags: [{}, {}],
      routing_policy: { rules: [{ from: 'red', to: 'red', protocol: 'tcp', ports: [22, 80] }] },
      validation: { probes: [{ role: 'kali', type: 'tcp_connect', port: 22 }] },
    },
  },
} as unknown as Scenario;

describe('scenario helpers', () => {
  it('builds titles and initials from the organization', () => {
    expect(defaultDrillTitle(scenario)).toBe('Kumpulan Bintang Utara — Enterprise File Breach');
    expect(initials(scenario)).toBe('KB');
  });
  it('uses the exercise name when there is no distinct organization', () => {
    const plain = { id: 2, name: 'x', title: 'Solo' } as unknown as Scenario;
    expect(defaultDrillTitle(plain)).toBe('Solo Drill');
  });
  it('de-duplicates template references and reads networks', () => {
    expect(templateRefs(scenario)).toEqual(['tpl-kali', 'tpl-web']);
    expect(networkRefs(scenario)).toEqual([
      { name: 'red', cidr: '10.0.0.0/24', vlan_id: 230 },
      { name: 'dmz', cidr: '', vlan_id: null },
    ]);
  });
  it('counts machines by their count, and objectives across both sides', () => {
    expect(summaryStats(scenario)).toEqual({ machines: 5, networks: 2, flags: 2, objectives: 3 });
  });
  it('labels counted VMs as a range', () => {
    expect(vmLabel({ vm_name: 'web', count: 3, role: 'web' })).toBe('web01–web03');
    expect(vmLabel({ vm_name: 'web', count: 3, role: 'web_2' }, 'web_2')).toBe('web02');
    expect(vmLabel({ role: 'blue_workstation' })).toBe('blue workstation');
    expect(scenarioVmLabel(scenario, 'web_3')).toBe('web03');
  });
  it('describes an attack-path step from the declared setup', () => {
    expect(attackPath(scenario)).toHaveLength(1);
    expect(pathSetup(scenario, 'kali')).toEqual({ networks: 'Red network', reach: 'Red network on TCP 22, 80' });
    expect(pathSetup(scenario, 'ghost')).toEqual({ networks: '', reach: '' });
  });

  it('names networks, systems, difficulty and length in plain words', () => {
    expect(['internal_vlan', 'dmz', 'public_vlan'].map(networkName)).toEqual(['Internal network', 'DMZ network', 'Public network']);
    expect(['tpl-win2022-ad-auto', 'tpl-opnsense', 'tpl-debian-base', 'custom'].map((template) => machineSystem({ template }))).toEqual(['Windows Server', 'OPNsense firewall', 'Linux', 'custom']);
    expect([120, 90, 30, null].map(durationLabel)).toEqual(['2 h', '1 h 30 min', '30 min', '']);
    expect(difficultyLabel('advanced')).toBe('Advanced');
  });

  it('searches what a person can read, not the field names', () => {
    const text = searchText({ ...scenario, tags: ['dmz'], vulnerabilities: [{ asset: 'web', issue: 'Open share', detail: 'No password', cve_ids: ['CVE-2021-44228'] }] } as unknown as Scenario);
    for (const found of ['bintang', 'file breach', 'dmz', 'open share', 'no password', 'cve-2021-44228']) expect(text).toContain(found);
    for (const hidden of ['issue', 'asset', 'cve_ids']) expect(text).not.toContain(hidden);
  });

  it('returns a brief only when the scenario documents one', () => {
    expect(scenarioBrief(scenario)).toBeNull();
    expect(scenarioBrief({ ...scenario, summary: '  Short brief.  ' } as unknown as Scenario)).toBe('Short brief.');
  });
});
