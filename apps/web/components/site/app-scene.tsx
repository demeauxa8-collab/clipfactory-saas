"use client";

// The row of the app, large: one long picture, the tall ones it gave (components/workspace/video-list.tsx).
// The film of the first screen lands on the first, its upright frame on the second.

import { motion, useTransform } from "motion/react";
import Image from "next/image";
import Link from "next/link";
import type { Route } from "next";
import * as React from "react";

import type landing from "@/content/landing.fr.json";

import s from "./app-scene.module.css";
import type { Passage } from "./passage";

type Copy = (typeof landing)["passage"];
type Clip = Copy["clips"][number];

const picture = (locale: string, name: string) => `/media/looks/${locale}/${name}.webp`;
const SIZES = "(min-width: 960px) 19vw, 31vw";

/** Behind a clip, its other version waits. */
function Clip({ clip, locale, twice }: { clip: Clip; locale: string; twice: boolean }) {
  return (
    <>
      {twice ? <Image className={s.behind} src={picture(locale, clip.behind)} alt="" width={540} height={960} sizes={SIZES} /> : null}
      <Image className={s.front} src={picture(locale, clip.picture)} alt={clip.alt} width={540} height={960} sizes={SIZES} />
      <span className={s.length}>{clip.length}</span>
    </>
  );
}

export function AppScene({
  copy,
  locale,
  source,
  twice,
  action,
  passage,
}: {
  copy: Copy;
  locale: string;
  /** The photograph of the film, in its colours. */
  source: { src: string; alt: string };
  twice: boolean;
  action: { href: Route; label: string };
  passage: Passage;
}) {
  const { refs, words, others, landed } = passage;
  const rise = useTransform(words, [0, 1], ["translate3d(0, 24px, 0)", "translate3d(0, 0px, 0)"]);
  // They come out of the video, one after the other.
  const second = useTransform(others, [0, 0.7], [0, 1]);
  const third = useTransform(others, [0.3, 1], [0, 1]);
  const secondFrom = useTransform(others, [0, 0.7], ["translate3d(-64px, 0, 0)", "translate3d(0px, 0, 0)"]);
  const thirdFrom = useTransform(others, [0.3, 1], ["translate3d(-64px, 0, 0)", "translate3d(0px, 0, 0)"]);
  const [first, ...rest] = copy.clips;

  // Still behind the film, nothing in it can be reached.
  return (
    <div className={s.scene} inert={passage.moves && !passage.arrived}>
      <motion.div className={s.head} style={{ opacity: words, transform: rise }}>
        <h2 id="passage-title">
          <span>{copy.titleA}</span> <span>{copy.titleB}</span>
        </h2>
        <p>{copy.body}</p>
      </motion.div>
      <div className={s.row}>
        <div className={s.video}>
          <div ref={refs.videoPlace} className={s.source}>
            <Image src={source.src} alt={source.alt} fill sizes="(min-width: 960px) 36vw, 100vw" />
          </div>
          <motion.div className={s.about} style={{ opacity: words }}>
            <h3>{copy.video}</h3>
            <p>{copy.source}</p>
            <p className={s.ready}>{copy.ready}</p>
            <Link className={s.action} href={action.href} data-start="">
              {action.label}
            </Link>
          </motion.div>
        </div>
        <ul className={s.clips}>
          <li>
            <div ref={refs.clipPlace} className={s.clip}>
              <motion.div className={s.whole} style={{ opacity: landed }}>
                <Clip clip={first!} locale={locale} twice={twice} />
              </motion.div>
            </div>
          </li>
          {rest.map((clip, index) => (
            <motion.li key={clip.length} style={index === 0 ? { opacity: second, transform: secondFrom } : { opacity: third, transform: thirdFrom }}>
              <div className={s.clip}>
                <Clip clip={clip} locale={locale} twice={twice} />
              </div>
            </motion.li>
          ))}
        </ul>
      </div>
    </div>
  );
}
