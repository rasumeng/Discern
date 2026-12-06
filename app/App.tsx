import { StatusBar } from 'expo-status-bar';
import { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
  KeyboardAvoidingView,
  Linking,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';

import { ask, learn, Lesson, lessons, Message, Progress, Reply } from './src/api';

type Stage = 'reading' | 'searching' | 'writing';
type Turn = {
  id: string;
  question: string;
  reply?: Reply; // final, checked answer
  stage?: Stage; // while waiting
  refs?: Record<string, string>; // evidence ID -> reference, known before writing starts
  partial?: string; // the answer as it streams in
};

const STAGE_LABEL: Record<Stage, string> = {
  reading: 'Reading your message…',
  searching: 'Searching Scripture…',
  writing: 'Writing…',
};

const SERIF = Platform.select({ ios: 'Georgia', default: 'serif' });
const C = {
  paper: '#F7F3EC',
  card: '#FFFDF9',
  ink: '#2A2520',
  muted: '#6F665C',
  line: '#E4DCCF',
  accent: '#3E5F55',
  warm: '#FBEFE3',
  warmLine: '#E8C9A8',
};

const SUGGESTIONS = [
  "I'm having trouble forgiving someone who hurt me",
  'I keep worrying about tomorrow',
  'How should I treat someone new to my community?',
];

// The last few finished exchanges, so Discern can follow the conversation. The server caps it too.
function historyOf(turns: Turn[]): Message[] {
  const messages: Message[] = [];
  for (const turn of turns) {
    if (!turn.reply) continue;
    const reply = turn.reply;
    const text = 'answer' in reply ? reply.answer : reply.kind === 'no_answer' ? reply.message : '';
    if (!text) continue; // skip connection errors: they aren't part of the conversation
    messages.push({ role: 'user', text: turn.question }, { role: 'assistant', text });
  }
  return messages.slice(-6);
}

// Model answers mark sources like [E2] or [E2, E3]; show them as plain verse references instead.
function withReferences(answer: string, byId: Record<string, string>) {
  return answer
    .replace(/\[\s*(E\d+(?:\s*[,\-–]\s*E?\d+)*)\s*\]/g, (_, ids: string) => {
      const refs = ids
        .split(/\s*,\s*/)
        .flatMap((part) => {
          const range = part.match(/^E(\d+)\s*[-–]\s*E?(\d+)$/); // "E1-E5" means E1..E5
          if (!range) return [part];
          const [from, to] = [Number(range[1]), Number(range[2])];
          return to >= from && to - from < 20 ? Array.from({ length: to - from + 1 }, (_, i) => `E${from + i}`) : [];
        })
        .map((id) => byId[id])
        .filter(Boolean);
      return refs.length ? `(${refs.join('; ')})` : '';
    })
    .replace(/\[[E\d,\-–\s]*$/, ''); // hide a marker that is only half streamed in
}

function Streaming({ turn }: { turn: Turn }) {
  return (
    <View style={styles.card}>
      <View style={styles.thinking}>
        <ActivityIndicator color={C.accent} />
        <Text style={styles.mutedBody}>{STAGE_LABEL[turn.stage ?? 'reading']}</Text>
      </View>
      {!!turn.partial && <Text style={styles.body}>{withReferences(turn.partial, turn.refs ?? {})}</Text>}
    </View>
  );
}

function PhoneLinks() {
  return (
    <View style={styles.linkRow}>
      <Pressable accessibilityRole="button" style={styles.linkButton} onPress={() => Linking.openURL('tel:988')}>
        <Text style={styles.linkText}>Call 988</Text>
      </Pressable>
      <Pressable accessibilityRole="button" style={styles.linkButton} onPress={() => Linking.openURL('sms:988')}>
        <Text style={styles.linkText}>Text 988</Text>
      </Pressable>
    </View>
  );
}

function HotlineLink() {
  return (
    <View style={styles.linkRow}>
      <Pressable accessibilityRole="button" style={styles.linkButton} onPress={() => Linking.openURL('tel:18007997233')}>
        <Text style={styles.linkText}>Call the DV Hotline</Text>
      </Pressable>
    </View>
  );
}

function ReplyView({ reply }: { reply: Reply }) {
  if (reply.kind === 'crisis') {
    return (
      <View style={[styles.card, styles.crisisCard]}>
        <Text style={styles.body}>{reply.answer}</Text>
        {reply.concern === 'abuse' ? <HotlineLink /> : <PhoneLinks />}
      </View>
    );
  }
  if (reply.kind === 'chat') {
    return (
      <View style={styles.card}>
        <Text style={styles.body}>{reply.answer}</Text>
      </View>
    );
  }
  if (reply.kind === 'no_answer') {
    // An invitation to say more, so it reads like the rest of the conversation, not an error.
    return (
      <View style={styles.card}>
        <Text style={styles.body}>{reply.message}</Text>
      </View>
    );
  }
  if (reply.kind !== 'answer') {
    return (
      <View style={styles.card}>
        <Text style={styles.mutedBody}>{reply.message}</Text>
      </View>
    );
  }
  return (
    <View style={[styles.card, reply.concern && styles.crisisCard]}>
      <Text style={styles.body}>
        {withReferences(reply.answer, Object.fromEntries(reply.citations.map((c) => [c.evidence_id, c.reference])))}
      </Text>
      {reply.concern === 'suicide' && <PhoneLinks />}
      {reply.concern === 'abuse' && <HotlineLink />}
      <Text style={styles.sectionLabel}>Scripture</Text>
      {reply.citations.map((c) => (
        <View key={c.evidence_id} style={styles.verse}>
          <Text style={styles.verseRef}>{c.reference}</Text>
          <Text style={styles.verseText}>{c.text}</Text>
        </View>
      ))}
      {reply.context.length > 0 && (
        <Text style={styles.context}>Read in context: {reply.context.join('; ')}</Text>
      )}
      <Text style={styles.note}>
        The explanation is generated and may be wrong. The verses are quoted exactly ({reply.citations[0]?.translation}).
      </Text>
    </View>
  );
}

function Chat() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const list = useRef<FlatList<Turn>>(null);

  async function send(text: string) {
    const question = text.trim();
    if (!question || busy) return;
    const id = String(Date.now());
    setDraft('');
    setBusy(true);
    setTurns((t) => [...t, { id, question, stage: 'reading' }]);
    const update = (change: Partial<Turn>) =>
      setTurns((t) => t.map((turn) => (turn.id === id ? { ...turn, ...change } : turn)));
    const reply = await ask(question, historyOf(turns), progressTo(update));
    update({ reply, partial: undefined });
    setBusy(false);
  }

  return (
      <KeyboardAvoidingView style={styles.flex} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>

        <FlatList
          ref={list}
          style={styles.flex}
          contentContainerStyle={styles.list}
          data={turns}
          keyExtractor={(t) => t.id}
          onContentSizeChange={() => list.current?.scrollToEnd({ animated: true })}
          keyboardShouldPersistTaps="handled"
          ListEmptyComponent={
            <View style={styles.empty}>
              <Text style={styles.emptyText}>What's on your mind? Ask about something you're facing.</Text>
              {SUGGESTIONS.map((s) => (
                <Pressable key={s} accessibilityRole="button" style={styles.suggestion} onPress={() => send(s)}>
                  <Text style={styles.suggestionText}>{s}</Text>
                </Pressable>
              ))}
            </View>
          }
          renderItem={({ item }) => (
            <View>
              <View style={styles.question}>
                <Text style={styles.questionText}>{item.question}</Text>
              </View>
              {item.reply ? <ReplyView reply={item.reply} /> : <Streaming turn={item} />}
            </View>
          )}
        />

        <View style={styles.composer}>
          <TextInput
            style={styles.input}
            value={draft}
            onChangeText={setDraft}
            placeholder="Ask a question"
            placeholderTextColor={C.muted}
            multiline
            maxLength={1000}
            accessibilityLabel="Your question"
          />
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Send"
            disabled={busy || !draft.trim()}
            onPress={() => send(draft)}
            style={[styles.send, (busy || !draft.trim()) && styles.sendDisabled]}
          >
            <Text style={styles.sendText}>Ask</Text>
          </Pressable>
        </View>
      </KeyboardAvoidingView>
  );
}

// Applies stream progress to one Turn; shared by Ask and Learn.
function progressTo(update: (change: Partial<Turn>) => void) {
  return (p: Progress) => {
    if (p.type === 'status') update({ stage: p.stage });
    else if (p.type === 'evidence') update({ refs: p.refs });
    else if (p.type === 'text') update({ partial: p.text });
    else update({ partial: '' }); // reset: drop the draft that failed checks
  };
}

function LessonView({ lesson, onBack }: { lesson: Lesson; onBack: () => void }) {
  const [step, setStep] = useState(0);
  const [parts, setParts] = useState<Record<number, Turn>>({});
  const part = parts[step];
  const loading = !!part && !part.reply;

  async function load(index: number) {
    const update = (change: Partial<Turn>) =>
      setParts((all) => ({ ...all, [index]: { ...all[index], ...change } }));
    setParts((all) => ({ ...all, [index]: { id: String(index), question: lesson.steps[index], stage: 'reading' } }));
    const reply = await learn(lesson.id, index, progressTo(update));
    update({ reply, partial: undefined });
  }

  useEffect(() => {
    if (!parts[step]) load(step);
  }, [step]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <ScrollView contentContainerStyle={styles.list}>
      <Pressable accessibilityRole="button" onPress={onBack} style={styles.back}>
        <Text style={styles.context}>‹ All lessons</Text>
      </Pressable>
      <Text style={styles.emptyText}>{lesson.title}</Text>
      <Text style={styles.sectionLabel}>
        Part {step + 1} of {lesson.steps.length}: {lesson.steps[step]}
      </Text>
      {part?.reply ? <ReplyView reply={part.reply} /> : <Streaming turn={part ?? { id: '', question: '' }} />}
      {part?.reply && part.reply.kind !== 'answer' && (
        <Pressable accessibilityRole="button" style={styles.suggestion} onPress={() => load(step)}>
          <Text style={styles.suggestionText}>Try again</Text>
        </Pressable>
      )}
      <View style={styles.linkRow}>
        {step > 0 && (
          <Pressable accessibilityRole="button" disabled={loading} style={[styles.linkButton, loading && styles.sendDisabled]}
            onPress={() => setStep(step - 1)}>
            <Text style={styles.linkText}>Previous</Text>
          </Pressable>
        )}
        {step < lesson.steps.length - 1 && (
          <Pressable accessibilityRole="button" disabled={loading} style={[styles.linkButton, loading && styles.sendDisabled]}
            onPress={() => setStep(step + 1)}>
            <Text style={styles.linkText}>Next: {lesson.steps[step + 1]}</Text>
          </Pressable>
        )}
      </View>
    </ScrollView>
  );
}

function Learn() {
  const [all, setAll] = useState<Lesson[] | null>();
  const [open, setOpen] = useState<Lesson | null>(null);
  const reload = () => {
    setAll(undefined);
    lessons().then(setAll);
  };
  useEffect(reload, []);

  if (open) return <LessonView lesson={open} onBack={() => setOpen(null)} />;
  if (all === undefined) return <ActivityIndicator color={C.accent} style={styles.flex} />;
  if (all === null) {
    return (
      <View style={styles.list}>
        <Text style={styles.mutedBody}>Couldn't load lessons. Check that the PC server is running.</Text>
        <Pressable accessibilityRole="button" style={styles.suggestion} onPress={reload}>
          <Text style={styles.suggestionText}>Try again</Text>
        </Pressable>
      </View>
    );
  }
  const kinds = [...new Set(all.map((l) => l.kind))];
  return (
    <ScrollView contentContainerStyle={styles.list}>
      {kinds.map((kind) => (
        <View key={kind} style={styles.group}>
          <Text style={styles.sectionLabel}>{kind}</Text>
          {all.filter((l) => l.kind === kind).map((l) => (
            <Pressable key={l.id} accessibilityRole="button" style={styles.suggestion} onPress={() => setOpen(l)}>
              <Text style={styles.verseRef}>{l.title}</Text>
              <Text style={styles.suggestionText}>{l.summary}</Text>
            </Pressable>
          ))}
        </View>
      ))}
    </ScrollView>
  );
}

type Tab = 'ask' | 'learn';

function Main() {
  const [tab, setTab] = useState<Tab>('learn');
  return (
    <SafeAreaView style={styles.screen} edges={['top', 'bottom']}>
      <View style={styles.header}>
        <Text style={styles.title}>Discern</Text>
        <View style={styles.tabs}>
          {(['learn', 'ask'] as Tab[]).map((t) => (
            <Pressable key={t} accessibilityRole="tab" accessibilityState={{ selected: tab === t }}
              onPress={() => setTab(t)} style={[styles.tab, tab === t && styles.tabOn]}>
              <Text style={[styles.tabText, tab === t && styles.tabTextOn]}>{t === 'learn' ? 'Learn' : 'Ask'}</Text>
            </Pressable>
          ))}
        </View>
      </View>
      {/* Both stay mounted so switching tabs keeps the conversation and the open lesson. */}
      <View style={[styles.flex, tab !== 'learn' && styles.hidden]}><Learn /></View>
      <View style={[styles.flex, tab !== 'ask' && styles.hidden]}><Chat /></View>
      <StatusBar style="dark" />
    </SafeAreaView>
  );
}

export default function App() {
  return (
    <SafeAreaProvider>
      <Main />
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  screen: { flex: 1, backgroundColor: C.paper },
  header: { paddingHorizontal: 20, paddingTop: 8, paddingBottom: 12, borderBottomWidth: 1, borderBottomColor: C.line },
  title: { fontFamily: SERIF, fontSize: 26, color: C.ink },
  tabs: { flexDirection: 'row', gap: 8, marginTop: 10 },
  tab: { borderRadius: 999, borderWidth: 1, borderColor: C.line, paddingVertical: 8, paddingHorizontal: 18, minHeight: 40, justifyContent: 'center' },
  tabOn: { backgroundColor: C.accent, borderColor: C.accent },
  tabText: { fontSize: 15, color: C.ink },
  tabTextOn: { color: '#FFFFFF', fontWeight: '600' },
  hidden: { display: 'none' },
  group: { gap: 10 },
  back: { minHeight: 44, justifyContent: 'center' },
  list: { padding: 16, gap: 16, flexGrow: 1 },
  empty: { flex: 1, justifyContent: 'center', gap: 10 },
  emptyText: { fontFamily: SERIF, fontSize: 20, lineHeight: 28, color: C.ink, marginBottom: 8 },
  suggestion: { borderWidth: 1, borderColor: C.line, borderRadius: 12, padding: 14, backgroundColor: C.card },
  suggestionText: { fontSize: 15, color: C.ink },
  question: { alignSelf: 'flex-end', maxWidth: '85%', backgroundColor: C.accent, borderRadius: 16, padding: 12, marginBottom: 10 },
  questionText: { color: '#FFFFFF', fontSize: 16, lineHeight: 22 },
  card: { backgroundColor: C.card, borderRadius: 16, borderWidth: 1, borderColor: C.line, padding: 16, gap: 10 },
  crisisCard: { backgroundColor: C.warm, borderColor: C.warmLine },
  body: { fontSize: 16, lineHeight: 24, color: C.ink },
  mutedBody: { fontSize: 15, lineHeight: 22, color: C.muted },
  sectionLabel: { fontSize: 13, fontWeight: '600', color: C.muted, marginTop: 6 },
  verse: { borderLeftWidth: 2, borderLeftColor: C.accent, paddingLeft: 12, gap: 2 },
  verseRef: { fontSize: 13, fontWeight: '600', color: C.accent },
  verseText: { fontFamily: SERIF, fontSize: 16, lineHeight: 24, color: C.ink },
  context: { fontSize: 14, color: C.accent },
  note: { fontSize: 12, lineHeight: 17, color: C.muted },
  thinking: { flexDirection: 'row', alignItems: 'center', gap: 10, padding: 8 },
  linkRow: { flexDirection: 'row', gap: 10 },
  linkButton: { backgroundColor: C.accent, borderRadius: 10, paddingVertical: 10, paddingHorizontal: 16, minHeight: 44, justifyContent: 'center' },
  linkText: { color: '#FFFFFF', fontWeight: '600', fontSize: 15 },
  composer: { flexDirection: 'row', alignItems: 'flex-end', gap: 8, padding: 12, borderTopWidth: 1, borderTopColor: C.line, backgroundColor: C.paper },
  input: { flex: 1, maxHeight: 120, minHeight: 44, backgroundColor: C.card, borderWidth: 1, borderColor: C.line, borderRadius: 12, paddingHorizontal: 14, paddingVertical: 10, fontSize: 16, color: C.ink },
  send: { backgroundColor: C.accent, borderRadius: 12, minHeight: 44, paddingHorizontal: 18, justifyContent: 'center' },
  sendDisabled: { opacity: 0.4 },
  sendText: { color: '#FFFFFF', fontWeight: '600', fontSize: 16 },
});
