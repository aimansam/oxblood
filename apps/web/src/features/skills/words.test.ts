import { expect, it } from 'vitest';
import type { Position } from './api';
import { choicesFor, chosenFor, trainsText, withChoice } from './words';

const position = (id: string, side: 'red' | 'blue', captain = false): Position => ({ id, side, name: id.toUpperCase(), about: '', skills: [], captain });
const all = [position('ext', 'red'), position('int', 'red'), position('log', 'blue'), position('resp', 'blue'), position('lead', 'blue', true)];

it('says what a scenario trains, and nothing when nothing is recorded', () => {
  const red = { job: 'Vulnerability Analysis', side: 'red', tasks: 2, skills: 3 };
  expect(trainsText([red])).toBe('Trains 2 tasks and 3 skills of Vulnerability Analysis.');
  expect(trainsText([red, { job: 'Incident Response', side: 'blue', tasks: 0, skills: 1 }])).toBe('Trains 2 tasks and 3 skills of Vulnerability Analysis, and 1 skill of Incident Response.');
  expect([trainsText([]), trainsText(undefined)]).toEqual([null, null]);
});

it('offers one position, all, or none for a side, but never the captain’s', () => {
  expect(choicesFor(all, 'blue').map((c) => c.label)).toEqual(['No position', 'LOG', 'RESP', 'LOG and RESP']);
  expect(choicesFor(all, 'blue', true)[0]).toEqual({ value: '', label: 'LEAD' });
  expect(choicesFor(all, 'red', true)[0].label).toBe('No position');
});

it('changes one side and keeps the other', () => {
  expect(chosenFor(all, 'red', ['log', 'int', 'ext'])).toBe('ext,int');
  expect(withChoice(all, 'red', ['ext', 'log'], 'int')).toEqual(['log', 'int']);
  expect(withChoice(all, 'red', ['ext', 'log'], '')).toEqual(['log']);
  expect(withChoice(all, 'blue', ['ext'], 'log,resp')).toEqual(['ext', 'log', 'resp']);
});
