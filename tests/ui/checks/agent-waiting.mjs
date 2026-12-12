// The behaviour checks of scenario agent-waiting (?scenario=agent-waiting of the fake backend), run once at 1600 px.
// Each check is [name, async (p, out) => ...]: p is the page (lib/edge.mjs Page), out the folder for pictures.
import {join} from 'node:path';
import {expect} from '../lib/probes.mjs';

export default [
    ['a permission prompt marks the collapsed panel and opens nothing', async (p, out) => {
      await p.waitFor("!!document.querySelector('#agent-pane').dataset.flag && " +
        "document.querySelector('#agentLamp').dataset.kind === 'wait'", 'the marker on the collapsed panel', 6000);
      expect(!!(await p.eval("document.querySelector('#agent-pane').dataset.collapsed")), 'the panel stayed collapsed');
      expect((await p.text('#agentState')).toLowerCase().includes('permission'), 'the state names the permission');
      expect((await p.eval("getComputedStyle(document.querySelector('#tabClaude')).backgroundColor")) !==
        'rgba(0, 0, 0, 0)', 'the Claude Code tab carries the marker');
      await p.shot(join(out, 'agent-waiting-1600-marker.png'));
      await p.click('#tabClaude');
      await p.waitFor("!document.querySelector('#agent-pane').dataset.collapsed && " +
        "!document.querySelector('#agent-pane').dataset.flag", 'the panel open, the marker gone');
      expect(await p.eval("document.querySelector('#agentLamp').dataset.kind === 'wait'"), 'still waiting once open');
    }],
    ['typing in the pane clears the wait', async (p) => {
      await p.eval("document.querySelector('#term textarea').focus(), true");
      await p.type('1');
      await p.waitFor("document.querySelector('#agentLamp').dataset.kind !== 'wait'", 'the wait cleared');
    }],
];
