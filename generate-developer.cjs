// Corpus preparation only. The committed manifest and WAVs define developer-v1.
const crypto = require('node:crypto')
const fs = require('node:fs')
const path = require('node:path')
const speech = require('./.tools/node_modules/mespeak')
if (require('./.tools/node_modules/mespeak/package.json').version !== '2.0.2') {
  throw Error('Use meSpeak 2.0.2')
}
speech.loadConfig(require('./.tools/node_modules/mespeak/src/mespeak_config.json'))
const voices = ['en-us', 'en-rp']
for (const voice of voices) {
  speech.loadVoice(require('./.tools/node_modules/mespeak/voices/en/' + voice + '.json'))
}

// Brackets mark the guarded span. The voice gets only the spoken prompt.
const prompts = [
  ['path-source', 'path',
    'Open Sources slash Derby Core slash Protocol dot Swift in the editor.',
    'Open [Sources/DerbyCore/Protocol.swift] in the editor.'],
  ['path-test', 'path',
    'Compare tests slash test underscore parser dot pie with the original.',
    'Compare [tests/test_parser.py] with the original.'],
  ['flag-help', 'flag',
    'Add dash dash help to the example.',
    'Add [--help] to the example.'],
  ['flag-verbose', 'flag',
    'Use dash dash verbose for the preview.',
    'Use [--verbose] for the preview.'],
  ['identifier-method', 'identifier',
    'Call get user by I D in camel case with the selected key.',
    'Call [getUserById] with the selected key.'],
  ['identifier-field', 'identifier',
    'Read user underscore I D from the response.',
    'Read [user_id] from the response.'],
  ['version-patch', 'version',
    'Test version one dot fourteen dot two on the Mac.',
    'Test version [1.14.2] on the Mac.'],
  ['version-release', 'version',
    'Compare release two dot zero dot five with the baseline.',
    'Compare release [2.0.5] with the baseline.'],
  ['package-ui', 'package',
    'Use Swift U I for the settings panel.',
    'Use [SwiftUI] for the settings panel.'],
  ['package-db', 'package',
    'Document the PostgreSQL connection settings.',
    'Document the [PostgreSQL] connection settings.'],
  ['polarity-off', 'polarity',
    'Do not enable caching for this test.',
    '[Do not enable] caching for this test.', ["Don't enable"]],
  ['polarity-on', 'polarity',
    'Enable caching for this test.',
    '[Enable] caching for this test.', ['Do enable']],
  ['correction-size', 'correction',
    'Limit the batch to twenty four, sorry, forty two items.',
    'Limit the batch to [42] items.', ['forty two', 'forty-two']],
  ['correction-delay', 'correction',
    'Set the delay to fifty, actually, fifteen seconds.',
    'Set the delay to [15] seconds.', ['fifteen']],
  ['paragraph-review', 'paragraph',
    'Review the patch period new paragraph do not change the public interface period',
    'Review the patch.\n\n[Do not change] the public interface.', ["Don't change"]],
  ['paragraph-summary', 'paragraph',
    'Summarize the failure period new paragraph list three possible causes period',
    'Summarize the failure.\n\nList [3] possible causes.', ['three']]
]

const directory = path.join(__dirname, 'suites', 'developer-v1')
fs.mkdirSync(directory, {recursive: true})
const rows = prompts.map(([id, category, spoken, marked, aliases], index) => {
  const speaker = voices[index % voices.length]
  const [, critical] = marked.match(/\[([^\]]+)\]/)
  const target = marked.replace('[' + critical + ']', critical)
  const audio = id + '.wav'
  const bytes = Buffer.from(speech.speak(spoken, {
    voice: 'en/' + speaker, speed: 155, rawdata: 'buffer'
  }))
  bytes.writeUInt32LE(bytes.length - 8, 4)
  bytes.writeUInt32LE(bytes.length - 44, 40)
  const sha256 = crypto.createHash('sha256').update(bytes).digest('hex')
  fs.writeFileSync(path.join(directory, audio), bytes)
  return {id, audio, sha256, spoken, target, speaker, category, critical,
    caseSensitive: aliases === undefined, aliases: aliases || []}
})
if (new Set(rows.map(row => row.sha256)).size !== rows.length) throw Error('Repeated recording')
fs.writeFileSync(path.join(directory, 'manifest.json'), JSON.stringify(rows, null, 2) + '\n')
