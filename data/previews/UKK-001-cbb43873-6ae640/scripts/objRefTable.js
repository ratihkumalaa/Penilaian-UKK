const C3 = self.C3;
self.C3_GetObjectRefTable = function () {
	return [
		C3.Plugins.Sprite,
		C3.Plugins.Text,
		C3.Plugins.Touch,
		C3.Plugins.Mouse,
		C3.Plugins.Audio,
		C3.Plugins.Touch.Cnds.OnTouchObject,
		C3.Plugins.System.Acts.GoToLayout,
		C3.Plugins.System.Cnds.CompareVar,
		C3.Plugins.System.Acts.AddVar,
		C3.Plugins.System.Cnds.OnLayoutStart,
		C3.Plugins.Text.Acts.SetText,
		C3.Plugins.System.Exps.tokenat,
		C3.Plugins.Audio.Acts.Play,
		C3.Plugins.Text.Acts.SetVisible
	];
};
self.C3_JsPropNameTable = [
	{latar: 0},
	{play: 0},
	{credit: 0},
	{exit: 0},
	{bg: 0},
	{soal1: 0},
	{jawaban1: 0},
	{jawaban2: 0},
	{Jawaban3: 0},
	{Touch: 0},
	{Jawaban4: 0},
	{Mouse: 0},
	{teksSalah2: 0},
	{cre: 0},
	{back: 0},
	{tekspoin: 0},
	{TeksAkhir: 0},
	{back2: 0},
	{musik: 0},
	{syaea: 0},
	{skor: 0},
	{soalke: 0},
	{poin: 0}
];

self.InstanceType = {
	latar: class extends self.ISpriteInstance {},
	play: class extends self.ISpriteInstance {},
	credit: class extends self.ISpriteInstance {},
	exit: class extends self.ISpriteInstance {},
	bg: class extends self.ISpriteInstance {},
	soal1: class extends self.ITextInstance {},
	jawaban1: class extends self.ITextInstance {},
	jawaban2: class extends self.ITextInstance {},
	Jawaban3: class extends self.ITextInstance {},
	Touch: class extends self.IInstance {},
	Jawaban4: class extends self.ITextInstance {},
	Mouse: class extends self.IInstance {},
	teksSalah2: class extends self.ITextInstance {},
	cre: class extends self.ISpriteInstance {},
	back: class extends self.ISpriteInstance {},
	tekspoin: class extends self.ITextInstance {},
	TeksAkhir: class extends self.ITextInstance {},
	back2: class extends self.ISpriteInstance {},
	musik: class extends self.IInstance {},
	syaea: class extends self.ISpriteInstance {}
}