// Generate a WAV on stdout only. Never play or write the utterance.
const fs = require('node:fs')
const speech = require('../.tools/node_modules/mespeak')
if (require('../.tools/node_modules/mespeak/package.json').version !== '2.0.2') {
  throw Error('Use meSpeak 2.0.2')
}
const {voice, speed, text} = JSON.parse(fs.readFileSync(0, 'utf8'))
if (!/^en(-[a-z]+)?$/.test(voice)) throw Error('Invalid voice')
speech.loadConfig(require('../.tools/node_modules/mespeak/src/mespeak_config.json'))
speech.loadVoice(require('../.tools/node_modules/mespeak/voices/en/' + voice + '.json'))
const bytes = Buffer.from(speech.speak(text, {
  voice: 'en/' + voice, speed: Math.round(speed * 155), rawdata: 'buffer'
}))
bytes.writeUInt32LE(bytes.length - 8, 4)
bytes.writeUInt32LE(bytes.length - 44, 40)
process.stdout.write(bytes)
