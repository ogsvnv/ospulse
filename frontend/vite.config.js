import {sveltekit} from '@sveltejs/kit/vite';
import {readFileSync} from 'node:fs';

const changelog = readFileSync(new URL('../CHANGELOG.md', import.meta.url), 'utf8');
const packageVersion = JSON.parse(
    readFileSync(new URL('./package.json', import.meta.url), 'utf8'),
).version;
const revision = process.env.OSPULSE_BUILD_REVISION || '';
const candidateVersion = process.env.OSPULSE_VERSION || packageVersion;
const validVersion = /^(?:[0-9]{2}\.(?:0[1-9]|1[0-2])\.(?:0[1-9]|[12][0-9]|3[01])\.[1-9][0-9]*|(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))$/.test(candidateVersion);
const version = validVersion ? candidateVersion : packageVersion;

export default {
    plugins: [sveltekit()],
    define: {
        __OSPULSE_CHANGELOG__: JSON.stringify(changelog),
        __OSPULSE_BUILD_REVISION__: JSON.stringify(/^[a-f0-9]{40}$/.test(revision) ? revision : ''),
        __OSPULSE_VERSION__: JSON.stringify(version),
    },
};
