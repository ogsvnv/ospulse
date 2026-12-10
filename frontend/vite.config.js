import {sveltekit} from '@sveltejs/kit/vite';
import {readFileSync} from 'node:fs';

const changelog = readFileSync(new URL('../CHANGELOG.md', import.meta.url), 'utf8');
const fallbackVersion = readFileSync(new URL('../VERSION', import.meta.url), 'utf8').trim();
const revision = process.env.OSPULSE_BUILD_REVISION || '';
const candidateVersion = process.env.OSPULSE_VERSION || fallbackVersion;
const validVersion = /^[0-9]{2}\.(0[1-9]|1[0-2])\.(0[1-9]|[12][0-9]|3[01])\.[1-9][0-9]*$/.test(candidateVersion);
const versionDate = validVersion ? new Date(Date.UTC(
    2000 + Number(candidateVersion.slice(0, 2)),
    Number(candidateVersion.slice(3, 5)) - 1,
    Number(candidateVersion.slice(6, 8)),
)) : null;
const validDate = versionDate
    && versionDate.getUTCFullYear() === 2000 + Number(candidateVersion.slice(0, 2))
    && versionDate.getUTCMonth() === Number(candidateVersion.slice(3, 5)) - 1
    && versionDate.getUTCDate() === Number(candidateVersion.slice(6, 8));
const version = validDate ? candidateVersion : fallbackVersion;

export default {
    plugins: [sveltekit()],
    define: {
        __OSPULSE_CHANGELOG__: JSON.stringify(changelog),
        __OSPULSE_BUILD_REVISION__: JSON.stringify(/^[a-f0-9]{40}$/.test(revision) ? revision : ''),
        __OSPULSE_VERSION__: JSON.stringify(version),
    },
};
