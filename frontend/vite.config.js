import {sveltekit} from '@sveltejs/kit/vite';
import {readFileSync} from 'node:fs';
const changelog = readFileSync(new URL('../CHANGELOG.md', import.meta.url), 'utf8');
const revision = process.env.OSPULSE_BUILD_REVISION || '';
export default {
    plugins: [sveltekit()],
    define: {
        __OSPULSE_CHANGELOG__: JSON.stringify(changelog),
        __OSPULSE_BUILD_REVISION__: JSON.stringify(/^[a-f0-9]{40}$/.test(revision) ? revision : ''),
    },
};
