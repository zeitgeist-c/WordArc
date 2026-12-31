use std::env;
use std::fs::File;
use std::io::{self, Read, Write};
use std::path::PathBuf;
use std::process::ExitCode;

use tinyasr::{DEFAULT_BEAM, Files, Models, Transcription};

const SAMPLE_RATE: u32 = 16_000;
const CHUNK_SAMPLES: usize = SAMPLE_RATE as usize * 30;

fn parse_wav_mono_16k(path: &PathBuf) -> Result<Vec<f32>, String> {
    let mut buf = Vec::new();
    File::open(path)
        .and_then(|mut f| f.read_to_end(&mut buf))
        .map_err(|e| format!("cannot read wav: {e}"))?;
    if buf.len() < 44 || &buf[0..4] != b"RIFF" || &buf[8..12] != b"WAVE" {
        return Err("invalid WAV header".into());
    }
    let mut pos = 12usize;
    let mut audio_format = 0u16;
    let mut channels = 0u16;
    let mut sample_rate = 0u32;
    let mut bits_per_sample = 0u16;
    let mut data_range: Option<(usize, usize)> = None;
    while pos + 8 <= buf.len() {
        let id = &buf[pos..pos + 4];
        let size = u32::from_le_bytes([buf[pos + 4], buf[pos + 5], buf[pos + 6], buf[pos + 7]]) as usize;
        pos += 8;
        let end = pos.saturating_add(size).min(buf.len());
        if id == b"fmt " && end - pos >= 16 {
            audio_format = u16::from_le_bytes([buf[pos], buf[pos + 1]]);
            channels = u16::from_le_bytes([buf[pos + 2], buf[pos + 3]]);
            sample_rate = u32::from_le_bytes([buf[pos + 4], buf[pos + 5], buf[pos + 6], buf[pos + 7]]);
            bits_per_sample = u16::from_le_bytes([buf[pos + 14], buf[pos + 15]]);
        } else if id == b"data" {
            data_range = Some((pos, end));
            break;
        }
        pos = end + (size & 1);
    }
    let (d0, d1) = data_range.ok_or_else(|| "WAV missing data chunk".to_string())?;
    if audio_format != 1 || bits_per_sample != 16 {
        return Err(format!("expected 16-bit PCM WAV (format={audio_format}, bits={bits_per_sample})"));
    }
    if sample_rate != SAMPLE_RATE {
        return Err(format!("expected 16 kHz WAV (got {sample_rate} Hz)"));
    }
    if channels == 0 {
        return Err("WAV has 0 channels".into());
    }
    let frame_bytes = channels as usize * 2;
    let frames = (d1 - d0) / frame_bytes;
    let mut out = Vec::with_capacity(frames);
    let data = &buf[d0..d0 + frames * frame_bytes];
    for frame in data.chunks_exact(frame_bytes) {
        let s = i16::from_le_bytes([frame[0], frame[1]]);
        out.push(s as f32 / 32768.0);
    }
    Ok(out)
}

fn json_escape(s: &str, out: &mut String) {
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => {
                let code = c as u32;
                out.push_str(&format!("\\u{code:04x}"));
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

fn read_text_file(path: &PathBuf) -> Result<String, String> {
    let mut s = String::new();
    File::open(path)
        .and_then(|mut f| f.read_to_string(&mut s))
        .map_err(|e| format!("cannot read prompt file: {e}"))?;
    Ok(s)
}

fn run() -> Result<(), String> {
    let mut model_path: Option<PathBuf> = None;
    let mut vad_path: Option<PathBuf> = None;
    let mut wav_path: Option<PathBuf> = None;
    let mut out_path: Option<PathBuf> = None;
    let mut prompt_file: Option<PathBuf> = None;
    let mut lang = String::from("tr");
    let mut threads = 4usize;
    let mut beam = DEFAULT_BEAM;

    let mut args = env::args_os().skip(1);
    while let Some(arg) = args.next() {
        let flag = arg.to_string_lossy().into_owned();
        let next_val = |it: &mut dyn Iterator<Item = std::ffi::OsString>| -> Result<std::ffi::OsString, String> {
            it.next().ok_or_else(|| format!("missing value for {flag}"))
        };
        match flag.as_str() {
            "--model" => model_path = Some(PathBuf::from(next_val(&mut args)?)),
            "--vad" => vad_path = Some(PathBuf::from(next_val(&mut args)?)),
            "--wav" => wav_path = Some(PathBuf::from(next_val(&mut args)?)),
            "--out" => out_path = Some(PathBuf::from(next_val(&mut args)?)),
            "--prompt-file" => prompt_file = Some(PathBuf::from(next_val(&mut args)?)),
            "--lang" => lang = next_val(&mut args)?.to_string_lossy().into_owned(),
            "--threads" => {
                let v = next_val(&mut args)?.to_string_lossy().into_owned();
                threads = v.parse::<usize>().map_err(|_| format!("invalid --threads: {v}"))?;
            }
            "--beam" => {
                let v = next_val(&mut args)?.to_string_lossy().into_owned();
                beam = v.parse::<usize>().map_err(|_| format!("invalid --beam: {v}"))?;
            }
            "--version" => {
                println!("wordarc-tinyasr {}", tinyasr::version());
                return Ok(());
            }
            other => return Err(format!("unknown argument: {other}")),
        }
    }

    let model_path = model_path.ok_or_else(|| "missing --model".to_string())?;
    let vad_path = vad_path.ok_or_else(|| "missing --vad".to_string())?;
    let wav_path = wav_path.ok_or_else(|| "missing --wav".to_string())?;
    let out_path = out_path.ok_or_else(|| "missing --out".to_string())?;

    let pcm = parse_wav_mono_16k(&wav_path)?;
    if pcm.is_empty() {
        return Err("recording is empty".into());
    }
    let total_secs = pcm.len() as f32 / SAMPLE_RATE as f32;

    let mut asr_bytes = Vec::new();
    File::open(&model_path)
        .and_then(|mut f| f.read_to_end(&mut asr_bytes))
        .map_err(|e| format!("cannot read model: {e}"))?;
    let mut vad_bytes = Vec::new();
    File::open(&vad_path)
        .and_then(|mut f| f.read_to_end(&mut vad_bytes))
        .map_err(|e| format!("cannot read vad: {e}"))?;

    let mut models = Models::load(Files { asr: &asr_bytes, vad: &vad_bytes })
        .map_err(|e| format!("model load failed: {e}"))?;
    drop(asr_bytes);
    drop(vad_bytes);
    models.set_threads(threads.max(1));

    let mut tx = Transcription::new(&models, &lang, beam.max(1))
        .map_err(|e| format!("transcription init failed: {e}"))?;

    if let Some(pf) = prompt_file {
        let prompt = read_text_file(&pf)?;
        let trimmed = prompt.trim();
        if !trimmed.is_empty() {
            let phrases: Vec<&str> = trimmed
                .split(['\n', '\r', ',', ';'])
                .map(str::trim)
                .filter(|p| !p.is_empty())
                .collect();
            if !phrases.is_empty() {
                tx.set_context_phrases(&phrases, 0.0);
            }
        }
    }

    let mut segments: Vec<(f32, f32, String)> = Vec::new();
    let emit_piece = |words: Vec<tinyasr::Word>, segs: &mut Vec<(f32, f32, String)>| {
        if words.is_empty() {
            return;
        }
        let start = words.first().map_or(0.0, |w| w.start);
        let end = words.last().map_or(start, |w| w.end);
        let mut text = String::new();
        for w in &words {
            if !text.is_empty() && !w.join {
                text.push(' ');
            }
            text.push_str(&w.text);
        }
        let clean = text.trim();
        if !clean.is_empty() {
            segs.push((start, end, clean.to_string()));
        }
    };

    let mut stderr = io::stderr();
    for chunk in pcm.chunks(CHUNK_SAMPLES) {
        tx.push(chunk);
        while let Some(words) = tx.next() {
            emit_piece(words, &mut segments);
            let _ = writeln!(stderr, "progress {:.3} {:.3}", tx.position(), total_secs);
        }
    }
    tx.finish();
    while let Some(words) = tx.next() {
        emit_piece(words, &mut segments);
        let _ = writeln!(stderr, "progress {:.3} {:.3}", tx.position(), total_secs);
    }

    let mut json = String::from("{\"segments\":[");
    for (idx, (start, end, text)) in segments.iter().enumerate() {
        if idx > 0 {
            json.push(',');
        }
        json.push_str(&format!("{{\"start\":{start:.3},\"end\":{end:.3},\"text\":"));
        json_escape(text, &mut json);
        json.push('}');
    }
    json.push_str("]}\n");

    let mut out = File::create(&out_path).map_err(|e| format!("cannot create output: {e}"))?;
    out.write_all(json.as_bytes()).map_err(|e| format!("cannot write output: {e}"))?;
    Ok(())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(msg) => {
            eprintln!("error: {msg}");
            ExitCode::FAILURE
        }
    }
}
