/*
 * gtracker: the G-tracker of 1999 (MAIN2.CPP and FMPLAY.CPP, for DOS) for
 * the Linux terminal, with ncurses for the screen and ALSA for the sound.
 *
 * The songs are the tracker's own .SNG files (SNG.HPP; Captor's are in
 * ../games_n_demos/Captor/assets/songs), and they play
 * as the original player played them: a row each speed + 1 ticks of the
 * PC's 18.2 Hz timer, tracks 1 - 9 on the 9 voices, a cell with an
 * instrument keying its voice off and on again at freqTable[note + 12 x
 * octave] with the instrument's patch. The voices are Captor's FM
 * synthesiser (synth.c) with the patches of
 * ../games_n_demos/Captor/assets/songs/PATCH.H, so the tracker sounds as
 * the game.
 *
 * usage: gtracker [-D alsa_device] song.sng
 */

#define _XOPEN_SOURCE_EXTENDED 1
#include <ncursesw/ncurses.h>
#include <alsa/asoundlib.h>
#include <locale.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#include "synth.h"

/*
 * The song file (SNG.HPP), little endian, as DJGPP laid it out
 */

#define SONG_MAGIC	0x4B525447	/* "GTRK" */
#define MAX_TRACKS	11
#define MAX_TICKS	4000
#define MAX_TICK	1000		/* the editor goes no further */
#define NMTRKS		9		/* tracks shown and played */
#define PIT_HZ		(1193182 / 65536.0)

typedef struct {
	uint32_t magic;
	uint32_t length;		/* rows; the player plays one more */
	uint8_t tracks, perc, use_gm, num_inst;
	uint32_t speed;			/* timer ticks between rows, less 1 */
	uint32_t reserved[24];
} sng_header;

typedef struct {
	uint8_t note;			/* 0 - 11 */
	uint8_t octave;			/* 0 - 8 */
	uint8_t instr;			/* 0: empty, 1 - 175: patch + 1 */
	uint8_t vol;
	uint32_t fx;
} sng_voice;

typedef struct {
	sng_voice voices[MAX_TRACKS];
} sng_tick;

typedef struct {
	sng_header header;
	sng_tick tick[MAX_TICKS];
} sng;

_Static_assert(sizeof(sng_header) == 112, "header");
_Static_assert(sizeof(sng_tick) == 88, "tick");

static sng* song;
static const char* song_file;
static int modified;

static sng* load_song(const char* name)
{
	FILE* f = fopen(name, "rb");
	sng* s;
	size_t n;

	if (!f)
		return NULL;
	s = calloc(1, sizeof(sng));
	n = fread(s, 1, sizeof(sng), f);
	fclose(f);
	if (n < sizeof(sng_header) || s->header.magic != SONG_MAGIC)
	{
		free(s);
		return NULL;
	}
	if (s->header.length > MAX_TICK)
		s->header.length = MAX_TICK;
	return s;
}

static sng* new_song(void)
{
	sng* s = calloc(1, sizeof(sng));

	s->header.magic = SONG_MAGIC;
	s->header.length = 15;
	s->header.tracks = 11;
	s->header.perc = 0;
	s->header.use_gm = 1;
	s->header.speed = 1;
	return s;
}

/* as the original: the header, then 'length' rows */
static int save_song(const sng* s, const char* name)
{
	FILE* f = fopen(name, "wb");
	int ok;

	if (!f)
		return 0;
	ok = fwrite(&s->header, sizeof(sng_header), 1, f) == 1 &&
	     fwrite(s->tick, sizeof(sng_tick), s->header.length, f) == s->header.length;
	return fclose(f) == 0 && ok;
}

/*
 * Playing: the audio thread renders a block at a time and follows the
 * song between blocks, with the original's timer: a tick of the PC timer
 * each 1 / 18.2 s, and a row each speed + 1 of them.
 */

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static snd_pcm_t* pcm;
static volatile int running = 1;
static int song_playing;
static int tick;			/* the row to play next, and the top of the view */
static int wait_ticks;
static double pit_time;			/* timer ticks due */

/* FMPlayNextTick() */
static void play_row(void)
{
	int i;

	for (i = 0; i < NMTRKS; i++)
	{
		const sng_voice* c = &song->tick[tick].voices[i];
		if (c->instr)
			syn_key_on(i, c->note + 12 * c->octave, c->instr - 1);
	}
}

/* the timer interrupt (tic_handler) */
static void timer_tick(void)
{
	if (wait_ticks++ == (int)song->header.speed)
	{
		wait_ticks = 0;
		play_row();
		tick++;
		if (tick > (int)song->header.length)
			tick = 0;
	}
}

static void* audio_thread(void* arg)
{
	int16_t block[SYN_BLOCK];

	(void)arg;
	while (running)
	{
		pthread_mutex_lock(&lock);
		if (song_playing)
		{
			pit_time += PIT_HZ / (SYN_RATE / SYN_BLOCK);
			while (pit_time >= 1)
			{
				pit_time -= 1;
				timer_tick();
			}
		}
		syn_block(block);
		pthread_mutex_unlock(&lock);

		snd_pcm_sframes_t n = snd_pcm_writei(pcm, block, SYN_BLOCK);
		if (n < 0)
			snd_pcm_recover(pcm, n, 1);
	}
	return NULL;
}

static int open_audio(const char* device)
{
	int err;

	if ((err = snd_pcm_open(&pcm, device, SND_PCM_STREAM_PLAYBACK, 0)) < 0 ||
	    (err = snd_pcm_set_params(pcm, SND_PCM_FORMAT_S16, SND_PCM_ACCESS_RW_INTERLEAVED,
				      1, (unsigned)(SYN_RATE + 0.5), 1, 60000)) < 0)
	{
		fprintf(stderr, "gtracker: ALSA device %s: %s\n", device, snd_strerror(err));
		return 0;
	}
	return 1;
}

/*
 * The screen, 80 x 25 as the original's text mode, in its colours: a DOS
 * attribute is background << 4 | foreground.
 */

static const short dos_to_curses[8] = {
	COLOR_BLACK, COLOR_BLUE, COLOR_GREEN, COLOR_CYAN,
	COLOR_RED, COLOR_MAGENTA, COLOR_YELLOW, COLOR_WHITE };

static attr_t dos_attr(int a)
{
	attr_t r = COLOR_PAIR(1 + ((a >> 4) & 7) * 8 + (a & 7));
	if (a & 8)
		r |= A_BOLD;
	return r;
}

static void init_colours(void)
{
	int f, b;

	start_color();
	for (b = 0; b < 8; b++)
		for (f = 0; f < 8; f++)
			init_pair(1 + b * 8 + f, dos_to_curses[f], dos_to_curses[b]);
}

static void put_str(int x, int y, int attr, const char* s)
{
	attrset(dos_attr(attr));
	mvaddstr(y, x, s);
}

static void put_wch(int x, int y, int attr, wchar_t ch)
{
	cchar_t c;
	wchar_t w[2] = { ch, 0 };

	setcchar(&c, w, dos_attr(attr), 0, NULL);
	mvadd_wch(y, x, &c);
}

/* a double lined box, as txt_box() */
static void box_at(int x1, int y1, int x2, int y2, int attr)
{
	int i;

	for (i = x1; i <= x2; i++)
	{
		put_wch(i, y1, attr, L'═');
		put_wch(i, y2, attr, L'═');
	}
	for (i = y1; i <= y2; i++)
	{
		put_wch(x1, i, attr, L'║');
		put_wch(x2, i, attr, L'║');
	}
	put_wch(x1, y1, attr, L'╔');
	put_wch(x2, y1, attr, L'╗');
	put_wch(x1, y2, attr, L'╚');
	put_wch(x2, y2, attr, L'╝');
}

#define BG		0x1f
#define TOP		4		/* the first row of the pattern */
#define ROWS		20

static const char* const notes[12] = {
	"C ", "C#", "D ", "D#", "E ", "F ", "F#", "G ", "G#", "A ", "A#", "B " };
static const char note_keys[12] = { 'z', 's', 'x', 'd', 'c', 'v', 'g', 'b', 'h', 'n', 'j', 'm' };

static struct { int x, y; } curs = { 9, TOP };
static int cur_track, cur_gadget, cur_instr = 1, cur_octave = 5;
static int jam;				/* the keys play notes, and change nothing */
static int selecting, sel_start, sel_end;	/* copying */
static sng_voice clip_board[ROWS];
static int clip_rows;			/* 0: empty */
static char status[60];

static void draw_screen(void)
{
	int i, j;
	char num[16];

	attrset(dos_attr(0x01));
	erase();
	if (COLS < 80 || LINES < 25)
	{
		attrset(A_NORMAL);
		mvprintw(0, 0, "gtracker needs a terminal of 80 x 25 or more (this is %d x %d)", COLS, LINES);
		refresh();
		return;
	}
	for (i = 0; i < NMTRKS + 1; i++)
		box_at(i * 8, 3, i * 8 + 7, 24, BG);
	box_at(0, 0, 79, 3, BG);
	attrset(dos_attr(BG));
	mvhline(1, 1, ' ', 78);
	mvhline(2, 1, ' ', 78);
	put_str(1, 1, BG, "   G-Tracker v1.0 by Taf    ");
	put_wch(1, 1, BG, L'♪');
	put_wch(29, 1, BG, L'♥');
	for (i = 0; i < NMTRKS; i++)
	{
		put_wch(7 + i * 8, 3, BG, L'╦');
		put_wch(8 + i * 8, 3, BG, L'╦');
	}
	put_wch(0, 3, BG, L'╠');
	put_wch(79, 3, BG, L'╣');

	/* the header: octave, play state, speed, length, instrument */
	snprintf(num, sizeof(num), "%d", cur_octave + 1);
	put_str(32, 1, 0x4f, num);
	if (song_playing)
		put_str(35, 1, 0xcf, "playing..");
	else
		put_str(35, 1, 0x4f, "stopped. ");
	if (jam)
		put_str(46, 1, 0xe0, " jam ");
	snprintf(num, sizeof(num), "speed %u", song->header.speed);
	put_str(53, 1, 0x3f, num);
	snprintf(num, sizeof(num), "%u", song->header.length);
	put_str(64, 1, 0x0f, "   ");
	put_str(64, 1, 0x5f, num);
	if (modified)
		put_str(70, 1, BG, "*");
	put_str(1, 2, 0x4f, "                       ");
	put_str(1, 2, 0x4f, syn_instrument_name(cur_instr));
	snprintf(num, sizeof(num), "%x", cur_instr);
	put_str(24, 2, 0x5f, "  ");
	put_str(24, 2, 0x5f, num);
	put_str(30, 2, BG, status);

	/* the rows, coloured by beat and bar */
	for (i = 0; i < ROWS; i++)
	{
		int pos = tick + i, a = 0x0f;
		if (pos & 4)
			a = 0x1f;
		if (pos & 16)
			a = (pos & 4) ? 0x3f : 0x2f;
		put_str(1, TOP + i, 0x0f, "_____ ");
		snprintf(num, sizeof(num), "%d", pos);
		put_str(1, TOP + i, a, num);
	}

	for (j = 0; j < NMTRKS; j++)
		for (i = 0; i < ROWS; i++)
		{
			int pos = tick + i, x = j * 8 + 9;
			const sng_voice* c = pos < MAX_TICKS ? &song->tick[pos].voices[j] : NULL;
			int sel = selecting && j == cur_track &&
				  pos >= sel_start && pos <= sel_end;

			put_str(x, TOP + i, sel ? 0x7f : BG, "___ __");
			if (c && c->instr)
			{
				snprintf(num, sizeof(num), "%d", c->octave + 1);
				put_str(x, TOP + i, sel ? 0x70 : BG, notes[c->note % 12]);
				put_str(x + 2, TOP + i, sel ? 0x70 : BG, num);
				snprintf(num, sizeof(num), "%02x", c->instr);
				put_str(x + 4, TOP + i, 0x4f, num);
			}
		}

	/* the cursor: over the note, the octave or the instrument */
	mvchgat(curs.y, curs.x, cur_gadget == 1 ? 1 : 2, A_REVERSE | A_BOLD, 0, NULL);

	if (LINES >= 29)
	{
		put_str(0, 25, 0x07, " notes zsxdcvgbhnjm (note column)   1-9 octave (octave column)   Del clear");
		put_str(0, 26, 0x07, " Enter instrument (instrument column)   +/- instrument   Tab/S-Tab octave");
		put_str(0, 27, 0x07, " F5 play  F6 stop  F8 speed  F9/F10 or >/< length  PgUp/PgDn/Home/End scroll");
		put_str(0, 28, 0x07, " ^C copy (up/down, ^C)  ^V paste  ^Z/u undo  Space jam  ^S save  Esc quit");
	}
	move(curs.y, curs.x);
	refresh();
}

static void set_status(const char* s)
{
	snprintf(status, sizeof(status), "%s", s);
}

/* preview a note on the cursor's track, as the original did */
static void sound_note(int note)
{
	syn_key_on(cur_track, note + 12 * cur_octave, cur_instr - 1);
}

/*
 * Undo: each edit keeps what it changes (the cells, the length and speed,
 * whether the song was saved), and Ctrl-Z puts the last one back.
 */

#define UNDO_LEVELS	256

static struct undo {
	uint32_t length, speed;
	int modified;
	int n;				/* cells kept */
	struct { int pos, track; sng_voice old; } cells[ROWS];
} undo_stack[UNDO_LEVELS];
static int undo_top, undo_count;	/* a ring of the last UNDO_LEVELS edits */

/* call before an edit */
static void begin_edit(void)
{
	struct undo* u = &undo_stack[undo_top];

	u->length = song->header.length;
	u->speed = song->header.speed;
	u->modified = modified;
	u->n = 0;
	undo_top = (undo_top + 1) % UNDO_LEVELS;
	if (undo_count < UNDO_LEVELS)
		undo_count++;
	modified = 1;
}

/* ... and before a cell of it changes */
static void keep_cell(int pos, int track)
{
	struct undo* u = &undo_stack[(undo_top + UNDO_LEVELS - 1) % UNDO_LEVELS];

	if (u->n < ROWS)
	{
		u->cells[u->n].pos = pos;
		u->cells[u->n].track = track;
		u->cells[u->n].old = song->tick[pos].voices[track];
		u->n++;
	}
}

static void undo(void)
{
	struct undo* u;
	int i;

	if (!undo_count)
	{
		set_status("nothing to undo");
		return;
	}
	undo_top = (undo_top + UNDO_LEVELS - 1) % UNDO_LEVELS;
	undo_count--;
	u = &undo_stack[undo_top];
	for (i = u->n - 1; i >= 0; i--)
		song->tick[u->cells[i].pos].voices[u->cells[i].track] = u->cells[i].old;
	if (u->speed != song->header.speed)
		wait_ticks = 0;
	song->header.length = u->length;
	song->header.speed = u->speed;
	modified = u->modified;

	/* the cursor to the first cell put back, scrolling to it if need be */
	if (u->n)
	{
		int pos = u->cells[0].pos;
		curs.x = u->cells[0].track * 8 + 9;
		if (pos < tick || pos >= tick + ROWS)
			tick = pos > ROWS / 2 ? pos - ROWS / 2 : 0;
		curs.y = TOP + pos - tick;
	}
	set_status("undone");
}

static void scroll_by(int d)
{
	tick += d;
	if (tick < 0)
		tick = 0;
	if (tick > MAX_TICK)
		tick = MAX_TICK;
	if (tick > (int)song->header.length)
	{
		begin_edit();
		song->header.length = tick;	/* as the original */
	}
}

static int confirm(const char* question)
{
	int k;

	put_str(30, 2, 0xcf, question);
	refresh();
	timeout(-1);
	k = getch();
	timeout(20);
	return k == 'y' || k == 'Y';
}

/* -> 0 to quit */
static int handle_key(int k)
{
	int pos, i;

	cur_track = (curs.x + 1) / 8 - 1;
	cur_gadget = (((curs.x + 1) % 8) >> 1) - 1;
	pos = curs.y - TOP + tick;

	if (selecting)
	{
		if (k == KEY_DOWN && sel_end - tick < ROWS - 1 && sel_end - sel_start < ROWS - 1)
			sel_end++;
		else if (k == KEY_UP && sel_end > sel_start)
			sel_end--;
		else if (k == 3 || k == '\n' || k == '\r' || k == KEY_ENTER)
		{
			for (i = 0; i <= sel_end - sel_start; i++)
				clip_board[i] = song->tick[sel_start + i].voices[cur_track];
			clip_rows = sel_end - sel_start + 1;
			selecting = 0;
			set_status("copied");
		}
		else if (k == 27)
			selecting = 0;
		return 1;
	}

	if (jam)
	{
		for (i = 0; i < 12; i++)
			if (k == note_keys[i])
			{
				sound_note(i);
				return 1;
			}
		if (k == ' ')
		{
			jam = 0;
			return 1;
		}
	}

	switch (k)
	{
	case 27:
		if (modified && !confirm("unsaved: quit? (y/n)"))
			return 1;
		return 0;
	case KEY_F(5):
		if (!song_playing)
		{
			tick = 0;
			wait_ticks = 0;
			pit_time = 0;
			song_playing = 1;
		}
		return 1;
	case KEY_F(6):
		if (song_playing)
		{
			song_playing = 0;
			syn_all_off();
		}
		else
			syn_silence();	/* kill any ringing notes */
		return 1;
	case KEY_F(1):
	case 19:			/* ^S */
		set_status(save_song(song, song_file) ? "saved" : "could not save!");
		if (status[0] == 's')
		{
			/* undoing past the save leaves the song unlike the file */
			for (i = 0; i < UNDO_LEVELS; i++)
				undo_stack[i].modified = 1;
			modified = 0;
		}
		return 1;
	case KEY_F(8):
		begin_edit();
		song->header.speed = (song->header.speed + 1) % 8;
		wait_ticks = 0;
		return 1;
	case KEY_F(9):
	case '>':
		if (song->header.length < MAX_TICK)
		{
			begin_edit();
			song->header.length++;
		}
		return 1;
	case KEY_F(10):
	case '<':
		if (song->header.length > 0)
		{
			begin_edit();
			song->header.length--;
		}
		return 1;
	case 26:			/* ^Z */
	case 'u':
		undo();
		return 1;
	case 3:				/* ^C: copy from here */
		selecting = 1;
		sel_start = sel_end = pos;
		set_status("copy: up/down, then ^C");
		return 1;
	case 22:			/* ^V: paste */
		if (clip_rows)
			begin_edit();
		for (i = 0; i < clip_rows && pos + i < MAX_TICKS; i++)
		{
			keep_cell(pos + i, cur_track);
			song->tick[pos + i].voices[cur_track] = clip_board[i];
		}
		return 1;
	case '+':
	case '=':
		cur_instr = cur_instr >= SYN_PATCHES ? 1 : cur_instr + 1;
		return 1;
	case '-':
	case '_':
		cur_instr = cur_instr <= 1 ? SYN_PATCHES : cur_instr - 1;
		return 1;
	case '\t':
		cur_octave = (cur_octave + 1) % 9;
		return 1;
	case KEY_BTAB:
		cur_octave = (cur_octave + 8) % 9;
		return 1;
	case ' ':
		jam = 1;
		return 1;
	case KEY_NPAGE:
		scroll_by(1);
		return 1;
	case KEY_PPAGE:
		scroll_by(-1);
		return 1;
	case KEY_SNEXT:
	case KEY_END:
		scroll_by(MAX_TICK);
		return 1;
	case KEY_SPREVIOUS:
	case KEY_HOME:
		tick = 0;
		return 1;
	case KEY_RIGHT:
	case KEY_SRIGHT:
		curs.x += k == KEY_SRIGHT ? 4 : 2;
		if ((curs.x + 1) % 8 == 0)
			curs.x += 2;
		if (curs.x > 77)
			curs.x = 9;
		return 1;
	case KEY_LEFT:
	case KEY_SLEFT:
		curs.x -= k == KEY_SLEFT ? 4 : 2;
		if ((curs.x + 1) % 8 == 0)
			curs.x -= 2;
		if (curs.x < 9)
			curs.x = 77;
		return 1;
	case KEY_UP:
	case KEY_SR:
		curs.y -= k == KEY_SR ? 2 : 1;
		if (curs.y < TOP)
		{
			curs.y = TOP;
			scroll_by(-1);
		}
		return 1;
	case KEY_DOWN:
	case KEY_SF:
		curs.y += k == KEY_SF ? 2 : 1;
		if (curs.y > TOP + ROWS - 1)
		{
			curs.y = TOP + ROWS - 1;
			scroll_by(1);
		}
		return 1;
	}

	if (pos >= MAX_TICKS)
		return 1;
	if (cur_gadget == 0)		/* the note */
	{
		if (k == KEY_DC || k == KEY_BACKSPACE || k == 127 || k == 8)
		{
			begin_edit();
			keep_cell(pos, cur_track);
			song->tick[pos].voices[cur_track].instr = 0;
		}
		for (i = 0; i < 12; i++)
			if (k == note_keys[i])
			{
				sng_voice* c = &song->tick[pos].voices[cur_track];
				begin_edit();
				keep_cell(pos, cur_track);
				c->note = i;
				c->instr = cur_instr;
				c->octave = cur_octave;
				sound_note(i);
			}
	}
	else if (cur_gadget == 1)	/* the octave */
	{
		if (k >= '1' && k <= '9')
		{
			begin_edit();
			keep_cell(pos, cur_track);
			song->tick[pos].voices[cur_track].octave = k - '1';
			cur_octave = k - '1';
		}
	}
	else if (cur_gadget == 2)	/* the instrument */
	{
		if (k == '\n' || k == '\r' || k == KEY_ENTER)
		{
			begin_edit();
			keep_cell(pos, cur_track);
			song->tick[pos].voices[cur_track].instr = cur_instr;
		}
	}
	return 1;
}

int main(int argc, char** argv)
{
	const char* device = "default";
	pthread_t thread;
	int opt, k, go = 1;

	while ((opt = getopt(argc, argv, "D:")) != -1)
	{
		if (opt == 'D')
			device = optarg;
		else
		{
			fprintf(stderr, "usage: %s [-D alsa_device] song.sng\n", argv[0]);
			return 1;
		}
	}
	if (optind != argc - 1)
	{
		fprintf(stderr, "usage: %s [-D alsa_device] song.sng\n", argv[0]);
		return 1;
	}
	song_file = argv[optind];
	song = load_song(song_file);
	if (!song)
	{
		FILE* f = fopen(song_file, "rb");
		if (f)
		{
			fclose(f);
			fprintf(stderr, "gtracker: %s is not a G-tracker song\n", song_file);
			return 1;
		}
		song = new_song();
		set_status("new song");
	}

	syn_init();
	if (!open_audio(device))
		return 1;
	pthread_create(&thread, NULL, audio_thread, NULL);

	setlocale(LC_ALL, "");
	set_escdelay(25);
	initscr();
	raw();
	noecho();
	keypad(stdscr, TRUE);
	init_colours();
	timeout(20);

	while (go)
	{
		pthread_mutex_lock(&lock);
		draw_screen();
		pthread_mutex_unlock(&lock);
		k = getch();
		if (k == ERR)
			continue;
		pthread_mutex_lock(&lock);
		if (k != 3 && !selecting)
			status[0] = 0;
		go = handle_key(k);
		cur_track = (curs.x + 1) / 8 - 1;
		cur_gadget = (((curs.x + 1) % 8) >> 1) - 1;
		pthread_mutex_unlock(&lock);
	}

	endwin();
	running = 0;
	pthread_join(thread, NULL);
	snd_pcm_drain(pcm);
	snd_pcm_close(pcm);
	return 0;
}
