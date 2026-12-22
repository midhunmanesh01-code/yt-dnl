import {copyFileSync, lstatSync, mkdirSync, readdirSync} from 'node:fs';

// Publish only known source files. Never merge an unknown tree into the output.
const files = [
    'index.html', 'static/favicon.svg', 'static/styles.css', 'static/providers.js',
    'static/video.js', 'static/history.js', 'static/script.js'
];
for (const dir of ['dist', 'dist/static']) {
    mkdirSync(dir, {recursive: true});
    if (!lstatSync(dir).isDirectory()) throw new Error('Invalid output directory');
    const prefix = dir === 'dist' ? '' : 'static/';
    for (const item of readdirSync(dir, {withFileTypes: true})) {
        if (!prefix && item.name === 'static' && item.isDirectory()) continue;
        if (!item.isFile() || !files.includes(prefix + item.name)) {
            throw new Error('Unexpected build output in ' + dir);
        }
    }
}
for (const file of files) {
    if (!lstatSync('frontend/' + file).isFile()) throw new Error('Invalid source ' + file);
    copyFileSync('frontend/' + file, 'dist/' + file);
}
