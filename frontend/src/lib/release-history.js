// The only source of release descriptions is the repository CHANGELOG.
export function parseHistory(markdown) {
    const releases = [];
    let release = null;
    let group = null;
    for (const raw of markdown.split(/\r?\n/)) {
        const line = raw.trim();
        if (line.startsWith('## ')) {
            const match = /^## (\d{2}\.\d{2}\.\d{2}\.\d+)(?:\s+(.+))?$/.exec(line);
            release = match
                ? {version: match[1], heading: match[2] || '', groups: []}
                : line === '## Исторические выпуски до CalVer'
                  ? {version: 'До CalVer', heading: '', groups: []}
                  : null;
            group = null;
            if (release) releases.push(release);
        } else if (release && line.startsWith('### ')) {
            group = {title:line.slice(4), lines:[]};
            release.groups.push(group);
        } else if (release && line) {
            if (!group) {
                group = {title:'Изменения',lines:[]};
                release.groups.push(group);
            }
            group.lines.push({bullet:line.startsWith('- '), text:line.replace(/^- /,'')});
        }
    }
    return releases;
}

// Only generate links to the project's numeric Issue/PR identifiers.
export function referenceParts(text) {
    return text.split(/((?:PR )?#\d+\b)/g).filter(Boolean).map(part => {
        const match = /^(PR )?#(\d+)$/.exec(part);
        return match ? {text:part,href:'https://github.com/ogsvnv/ospulse/'+(match[1]?'pull/':'issues/')+match[2]} : {text:part};
    });
}
