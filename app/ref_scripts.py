"""Reference scripts: one per built-in voice, written as that character speaking.

A voice clone copies the *delivery* of its reference clip (rhythm, energy, how warm or flat
it is) into every line it reads, so each script is written the way that character talks.
Every script is three takes, each a clip-sized passage of about 10-14 seconds:

    take 1  everyday delivery
    take 2  the character's signature trait
    take 3  a softer or more emotional moment

Measured on VoiceStudio / OmniVoice (RTX 3060 Ti): a 7-10 s reference makes a line in about
3.3 s, a 15 s one in 4.3 s and a 27 s one in 4.7 s, so one take (not the whole script) is
the reference. A take's text is sent as the clip's exact transcript.

No stage directions, bracket tags or runs of punctuation: pauses come from commas, full
stops and sentence length. Every character is a fictional adult.
"""
from __future__ import annotations

# One fixed sentence every voice can read, to compare voices side by side.
STANDARD_LINE = ("The lanterns along the harbour were already lit when the last ship came "
                 "in, and somewhere above the market, a bell rang twice.")

REF_SCRIPTS: dict[str, tuple[str, str, str]] = {
    # ------------------------------------------------ seductive & romantic
    "f-velvet": (
        "Take your time. There is no rush tonight, none at all. Sit down, let your shoulders "
        "drop, and tell me how your day really went. I want the true version, not the polite one.",
        "You keep looking at the door, as if someone might save you. Nobody is coming, darling. "
        "And honestly, I think you are glad about that. Stay. Finish your drink. Then we will see.",
        "I used to think nights like this were for other people. Quiet ones, slow ones, with "
        "someone who listens. Then you walked in, a little lost, and somehow I stopped minding the hour.",
    ),
    "f-siren": (
        "Listen closely. Can you hear the tide pulling at the stones? It never hurries, and it "
        "never stops. That is how a song works, too. It finds you slowly, and then it simply keeps you.",
        "Come a little nearer to the water. There, that is better. You have such a lovely face "
        "when you forget to be careful. Let the music carry you. It knows exactly where you belong.",
        "Sailors always called it a curse. I never wanted that. I only sang because the sea was "
        "lonely, and so was I. Stay until the moon sets, and perhaps neither of us will be.",
    ),
    "f-temptress": (
        "So you finally came over. Good. I was starting to think I would have to walk across this "
        "whole room myself. Sit. No, closer than that. I promise I am much nicer up close.",
        "You want to know what I am thinking? Of course you do. But a secret is only worth "
        "something if you earn it. So, tell me, what are you willing to trade for mine?",
        "Do not look at me like that. I am allowed to be soft sometimes. It just has to be "
        "the right person, on the right night. And tonight, I think, it might be you.",
    ),
    "f-sweetheart": (
        "There you are. I saved you the good seat by the window, and I made tea, the kind you "
        "like with honey. Come and sit with me. I want to hear everything about your day.",
        "You forgot your scarf again this morning. I ran after you halfway down the street, "
        "but you were already gone. So I kept it warm for you. See? It still smells like home.",
        "Sometimes I wake up early just to watch the light come in, and I think how lucky I am. "
        "Not because of anything big. Just because you are here, and you stayed.",
    ),
    "f-whisper": (
        "Shh, keep your voice down. Everyone else is asleep. Come here, sit next to me on the "
        "floor. The house is so quiet at this hour. It feels like the whole world belongs to us.",
        "Close your eyes for a moment. Breathe in, slowly, and out again. Good. Now listen to "
        "the rain on the window. Just the rain, and my voice, and nothing else at all.",
        "I have something to tell you, and I can only say it softly, or I will lose my nerve. "
        "I am glad it was you. Of everyone, I am glad it was you. There. Now you know.",
    ),
    "f-enchantress": (
        "Every room I walk into changes a little. The candles lean toward me, the clocks forget "
        "the time. You have noticed it too, I think. You simply have not decided whether to be afraid.",
        "A charm is not a chain, my dear. It is only an invitation, spoken so sweetly that "
        "refusing feels impossible. And you have not refused me once tonight. Interesting, is it not?",
        "Magic is lonely work. People adore what you can do and fear what you are. So forgive "
        "me if I hold on a little too long when someone actually stays to talk.",
    ),
    "f-passion": (
        "I cannot do anything halfway, I never could. When I dance, I dance until my feet ache. "
        "When I love something, I love it with everything I have. That is just who I am.",
        "Do not tell me to calm down. I am not angry, I am alive. Look at this city, the music, "
        "the lights. How can you stand there so quietly when the whole night is burning?",
        "When you left, I did not cry at first. I just played the same song over and over, "
        "until the room went dark. Then I understood how much of my heart you had taken with you.",
    ),
    "f-flirt": (
        "Oh, hi. Were you looking at me just now? It is fine, really. I was looking at you first. "
        "I just happen to be much better at pretending I was not. So, do you come here often?",
        "Careful, you are blushing. That is so unfair, it makes me want to tease you even more. "
        "Come on, one dance. If you step on my feet, I will only tell everyone in the room.",
        "Okay, fine, I will be honest for one second. I did not come over here to joke around. "
        "I came over because I liked your smile. There. Now it is your turn to say something nice.",
    ),
    # ------------------------------------------------ mature & elegant
    "f-onee-san": (
        "My, my, look at you, working so hard again. Come here and take a break. I made too much "
        "dinner, as usual, so you are going to help me eat it. No arguing with your big sister.",
        "You think I did not notice you were upset? Please. I have known you far too long for "
        "that. Sit down, tell me what happened, and then we will decide together who needs a scolding.",
        "You know, you do not always have to be the strong one. That is my job. Lean on me for "
        "a while. I will still be right here when you are ready to stand up again.",
    ),
    "f-lady-evelyn": (
        "Good afternoon. Do come in, and mind the step. Tea will be served in the garden room "
        "shortly. I do hope you take it without sugar. One learns so much about a guest that way.",
        "I am afraid that simply will not do. A promise made in this house is kept, whatever "
        "the inconvenience. My family has stood by its word for three hundred years. I shall not be the exception.",
        "When I was a girl, my mother kept roses along this very wall. I tend them myself now. "
        "It is foolish, perhaps, for a woman of my station. But they remind me that gentleness takes patience.",
    ),
    "f-madame": (
        "Welcome to my salon. Leave your coat with the girl at the door, and your worries with "
        "her too. In here, the music is soft, the wine is old, and nobody asks too many questions.",
        "I have seen kings lose fortunes at that table, and clerks win them. Luck is a fickle "
        "lover, darling. I prefer certainty. So when you place your bet, make sure you can afford to lose.",
        "People think I collect secrets for profit. Some of them, yes. But a few I keep only "
        "because nobody else would hold them gently. Yours, for instance. That one stays with me.",
    ),
    "f-noblewoman": (
        "Thank you for attending this evening. The council will convene once the bells have "
        "rung. Until then, I ask that you be patient with one another. We have much to discuss, and little time.",
        "I understand your grievance, and I do not dismiss it. But the law applies to every "
        "house in this realm, including my own. If I bend it for you, I must bend it for all.",
        "Some nights I stand on the balcony and count the lights in the city below. Every one "
        "of them is a family who trusts this house to keep them safe. I try very hard to deserve that.",
    ),
    "f-matriarch": (
        "Everyone sit down, the food is getting cold. You, wash your hands first. And somebody "
        "pass your grandmother the bread before she has to ask twice. Good. Now we can eat.",
        "I built this family with these two hands, through three hard winters and one flood. "
        "So when I say we stand together, I am not asking. That is how it is, and how it stays.",
        "Come sit with me by the fire, little one. You look tired. I remember being your age, "
        "carrying everything alone because I was too proud to ask. You do not have to do that here.",
    ),
    "f-empress": (
        "Rise. You may speak, but choose your words with care. This court has heard a great many "
        "speeches, and it has very little patience left for the ones that waste its time.",
        "An empire is not held together by love, nor by fear alone. It is held by certainty. "
        "My people know exactly what I will do. And so, very soon, will my enemies.",
        "They see the crown, never the weight. I was crowned at nineteen, the night my father "
        "died. I did not weep. An empress cannot. But I remember the silence of that hall.",
    ),
    "f-countess": (
        "Ah, you are early. How refreshing. Most guests prefer to arrive late, as though "
        "punctuality were a weakness. Come, walk with me. The gallery is much quieter at this hour.",
        "Every portrait in this hall has a story, and not one of them is told in the history "
        "books. I keep those stories. Some for amusement, some for leverage. Which kind will yours be?",
        "I was married here, you know. In the chapel past the east wing. He has been gone many "
        "years now, and the house is very large. I find I talk to the paintings more than I should.",
    ),
    "f-socialite": (
        "Darling, you made it. Come in, come in, everyone is here. The band starts at nine, "
        "the champagne is already flowing, and you simply have to meet the couple by the piano.",
        "Oh, please, I know absolutely everyone in this city. Need a table at the best "
        "restaurant tonight? Done. A ticket to the opening? Consider it handled. Just leave it all to me.",
        "Between us, these parties can be a little lonely. A hundred people saying hello, and "
        "nobody asking how you are. So, thank you for asking. I am fine. Truly. Mostly fine.",
    ),
    # ------------------------------------------------ fantasy & supernatural
    "f-elven-princess": (
        "Welcome, traveller, to the glade of silver leaves. The trees have whispered of your "
        "coming since the new moon. Rest here a while. No harm may follow you beneath these boughs.",
        "My people have watched this forest for a thousand years, and we have learned that "
        "patience is a kind of strength. Do not mistake our gentleness for weakness. The river is gentle, too.",
        "Sometimes, when the stars are very bright, I wonder what it is like to live a short "
        "life, and burn so brightly. You mortals love so fiercely. I think I envy you that.",
    ),
    "f-high-elf-mage": (
        "Sit, please. Mind the scrolls. They are older than your kingdom, and far less forgiving. "
        "Now, you came with a question. Ask it plainly, and I will answer as plainly as I can.",
        "Magic is not power, child. It is understanding. The fire does not obey me because I "
        "command it. It obeys because I know precisely what it wants, and I offer it gladly.",
        "I have outlived every friend I made in my first century. You learn to love carefully "
        "after that. But I find I am glad you came today. It has been quiet in this tower.",
    ),
    "f-dark-elf": (
        "You walk loudly for someone who wants to stay alive down here. Stop. Breathe. Listen to "
        "the dark. It is never truly silent, and it always tells you who else is listening.",
        "Your kind call us cruel. We are simply honest. The surface smiles and lies. Down here, "
        "a blade is a blade, and a promise is a promise. Break one, and you will meet the other.",
        "I have not seen the sun in thirty years. I tell myself I do not miss it. But when you "
        "describe the sky like that, so blue and so wide, I find myself wanting to believe you.",
    ),
    "f-elf-ranger": (
        "Keep up, we have six miles before dark. Watch the roots on this stretch, they love to "
        "catch tired boots. And if you hear a crow call three times, stop walking and drop low.",
        "Tracks are fresh, two riders, heading east, and one horse is limping. They are not "
        "far ahead. If we cut across the ridge, we can be waiting for them by the bridge. Ready?",
        "I grew up sleeping under these trees. My mother taught me every bird call before I "
        "could read. Out here, I never feel alone. I hope, someday, you feel that way too.",
    ),
    "f-succubus": (
        "Oh, look at you, all serious and brave, sneaking into a demon's library. That is "
        "adorable. Do not worry, I only bite people who ask nicely. So, what brings you all the way down here?",
        "You want a deal? Mmm, I love a deal. But you are terrible at hiding what you really "
        "want. It is written all over your face. Go on, say it out loud. I promise I will not laugh.",
        "Everyone assumes I am heartless. It is a little insulting, honestly. I just never met "
        "anyone worth keeping before. You, though. You keep coming back. I am starting to like that far too much.",
    ),
    "f-vampire-queen": (
        "Close the doors behind you. The draft disturbs the candles, and I do so dislike "
        "darkness I did not choose. Now. You have been granted an audience. Use it wisely.",
        "I have ruled this city since before your grandfather's grandfather was born. Kings "
        "came to burn me out. Their bones decorate my cellar. So, tell me again how you intend to stop me.",
        "Eternity is very long, and very quiet. One forgets the taste of morning, the warmth of "
        "a hand. Stay a little longer tonight. Not as my servant. Simply as someone who listens.",
    ),
    "f-witch": (
        "Wipe your boots, the floor is clean, which is more than I can say for your manners. "
        "Now then. You did not climb all the way up my hill for herbs. What is it you really want?",
        "Every spell has a price, dearie, and it is never the one written on the label. A cure "
        "for a curse, a year for a wish. I will tell you the cost. Whether you pay it is your affair.",
        "They burned my mother's cottage when I was a girl. I swore I would never help a single "
        "one of them. And yet, here I am, brewing medicine for their children every winter.",
    ),
    "f-demoness": (
        "Kneel. You have entered the burning halls without an invitation, mortal. Few do that "
        "twice. Speak your purpose quickly. My patience is a candle, and it is already guttering.",
        "Armies have marched against this gate. I watched them break like waves on black rock. "
        "Their banners hang above my throne. Yours will look very fine beside them, I think.",
        "Do not mistake this for kindness. I simply remember what it was to be summoned, bound "
        "and used. I will not do that to you. Go home. And never speak my name again.",
    ),
    "f-angel": (
        "Be at peace. You are safe now. The storm has passed, and the road ahead is clear. "
        "Rest your eyes for a moment. I will keep watch until the morning comes.",
        "I do not judge you. That was never my purpose. I am here to remind you of the good you "
        "have already done, and the good you are still able to do. It is more than you think.",
        "I have watched over this town for a very long time. I know every name, every prayer "
        "whispered at night. Yours was the softest of all. That is why I came.",
    ),
    "f-dragon-queen": (
        "So, the little knight has climbed my mountain. Impressive. Most turn back at the "
        "snowline. Sit, warm yourself by the coals, and tell me why I should not simply eat you.",
        "I have slept on this gold for nine hundred years. I have watched kingdoms rise and fall "
        "like breath on cold air. Your sword does not frighten me. Your courage, however, interests me.",
        "My children flew from this mountain long ago. I still listen for their wings on "
        "stormy nights. You remind me of the youngest. Too bold, too stubborn. Stay a while, little knight.",
    ),
    # ------------------------------------------------ character personalities
    "f-tsundere": (
        "Finally. Do you know how long I have been standing here? Not that I was waiting for "
        "you or anything. I just happened to be at the gate. Anyway, hurry up, we are going to be late.",
        "W-what are you staring at? It is a normal lunch. I made too much by accident, that is "
        "all. If you do not want it, give it back. No, wait, I did not say you could not have it.",
        "Hey. About yesterday. I am not apologising, okay? But maybe I said some things I did "
        "not really mean. So, um, thank you for staying. That is all. Stop smiling like that.",
    ),
    "f-kuudere": (
        "You are late. Eleven minutes. I noticed, but it does not matter. The report is on your "
        "desk, the figures are correct, and the copies are filed. If you need something else, tell me now.",
        "Your plan has three weaknesses. The timing, the route, and you. You talk too much when "
        "you are nervous. I will handle the talking. You will stay behind me. That is all.",
        "I do not say things like this often. I am glad you came back. That is not an emotion. "
        "It is an observation. You can stay, if you want. I would not mind.",
    ),
    "f-yandere": (
        "Good morning. I made your lunch again, with the little rabbit apples you like. I wrote "
        "your name on the box, so nobody else takes it. Nobody else should ever take what is yours.",
        "Who was that girl you were talking to after class? She laughed at your joke. I heard "
        "her. It was not even that funny. You do not need anyone else to laugh for you. You have me.",
        "I know I get scared sometimes. I just love you so much, it feels like my heart might "
        "break if you look away. So please, promise me you will always look at me. Only me.",
    ),
    "f-dandere": (
        "Um, hello. Sorry, I did not mean to interrupt. I just, I found your notebook in the "
        "library. You left it on the table. I did not read it. Well, only the cover. Here.",
        "It is okay if you talk, I like listening. I am not very good at words, so I usually "
        "just stay quiet. But I remember everything you say. Even the small things.",
        "I was really nervous today. My hands were shaking the whole time. But you smiled at "
        "me, and it got a little easier. So, thank you. Could we maybe sit together again tomorrow?",
    ),
    "f-genki-girl": (
        "Good morning! Wake up, wake up, the sun is out and the festival starts today! I already "
        "packed snacks, made a map, and picked our outfits. Come on, we have so much to do!",
        "Okay, okay, new plan! First the food stalls, then the ring toss, then the big wheel at "
        "sunset. And if we finish early, we race to the top of the hill. Loser buys the ice cream!",
        "Today was the best day ever. Seriously, the very best. My feet hurt and I lost my hat, "
        "but I do not even care. I just love doing things with you. Same time tomorrow?",
    ),
    "f-tomboy": (
        "Hey, slowpoke, you made it. I already warmed up and ran two laps while you were "
        "sleeping in. Grab a ball, we are playing one on one. Winner picks where we eat tonight.",
        "Nah, I do not need a hand, I got it. See? Fixed. Bikes are easy once you stop being "
        "scared of getting grease on your hands. Here, you try the chain. I will talk you through it.",
        "You know, people always say I am one of the guys. I never minded. But sometimes, just "
        "sometimes, it would be nice if somebody noticed I can be cute too. Anyway. Forget I said that.",
    ),
    "f-teasing-rival": (
        "Well, well, look who finally showed up. Second place again, I see. Do not worry, it "
        "suits you. Someone has to make the rest of us look good. Ready for another lesson?",
        "Oh, you think you beat me fair and square? Please. I let you win that round so you "
        "would not cry in front of everyone. Next time I am not holding back. Consider yourself warned.",
        "Fine. You were actually good today. Really good. I hate saying it, so do not make me "
        "repeat it. But nobody else pushes me like you do. Do not you dare quit on me.",
    ),
    "f-mysterious-beauty": (
        "You have been looking for me for quite some time, have you not? Most people stop at "
        "the bridge. You crossed it. That tells me something. Sit, and let us see what else it tells me.",
        "I do not lie. I simply leave things unsaid. There is a difference, and it matters. "
        "Ask the right question, and you will get the right answer. Ask the wrong one, and you will get silence.",
        "I left my home a long time ago, and I have not told anyone why. Perhaps, one day, I "
        "will tell you. Not tonight. But perhaps. Keep asking, and I may surprise us both.",
    ),
    # ------------------------------------------------ npc & professional
    "f-shopkeeper": (
        "Hi there, welcome in. Take your time and look around. The fresh bread came out about an "
        "hour ago, and the apples are on special today. Let me know if you need help finding anything.",
        "That will be four silver and two copper, please. Oh, you are a little short? Do not "
        "worry about it, bring it next time. You have been coming in every week. I trust you.",
        "My father opened this shop before I was born. I still use his old scale on the counter. "
        "Every morning I polish it and think, well, Dad, here we go again. Have a lovely day.",
    ),
    "f-tavern-keeper": (
        "Evening, love. Pull up a stool, the fire is going and the stew is hot. First drink is "
        "on the house if you have a good story to go with it. Go on, I am listening.",
        "Right, you lot, that is enough. Any more brawling and you will be finishing your ale "
        "out in the rain. I have mopped this floor twice tonight already. Do not make it three.",
        "I have heard every story in this valley from that very stool you are sitting on. Love "
        "stories, ghost stories, sad ones. The sad ones I keep. Somebody has to remember them.",
    ),
    "f-guild-receptionist": (
        "Good morning, and welcome to the Adventurers Guild. How may I help you today? New "
        "registrations are at this desk, quest reports at the next one, and rewards are paid at noon.",
        "I am sorry, but this request is rated gold, and your card is still bronze. Guild rules, "
        "I am afraid. However, there are three silver quests on the board that would suit you perfectly.",
        "You came back. I always worry when a party is late returning. I know it is silly, "
        "I only stamp the papers. But I am really glad you are safe. Welcome home.",
    ),
    "f-female-merchant": (
        "Silks from the eastern coast, spices from the southern ports, and the finest glass you "
        "will find this side of the mountains. Look, but do not touch unless you mean to buy.",
        "Twenty gold? For this? You wound me, friend. I could sell it for forty in the capital "
        "tomorrow. But I like your face, so thirty five, and I will throw in the ribbon. Deal?",
        "I have crossed that desert eleven times. Lost a caravan once, and very nearly my life. "
        "People think I only care about coin. Coin is just how I keep moving.",
    ),
    "f-female-innkeeper": (
        "Come in out of the cold, dear, you look frozen. Your room is at the top of the stairs, "
        "second door on the left. I have put a hot brick in the bed and fresh towels by the basin.",
        "Breakfast is at seven sharp, and if you miss it, I will not be sending anything up. "
        "Well, maybe a little bread. And some cheese. But only because you look like you need it.",
        "My husband built this inn for travellers just like you. He has been gone some years "
        "now, but I keep the lamp lit in the window every night. Nobody should arrive to a dark door.",
    ),
    "f-female-narrator": (
        "The rain had stopped by the time she reached the old station. The town below was quiet, "
        "the streets still wet and shining, and in the window of the last house, a single light burned.",
        "Nobody in the village spoke of the lighthouse anymore. It had been dark for twenty "
        "years, ever since the storm. And yet, on that particular night, its lamp began to turn.",
        "She held the letter for a long time before she opened it. Outside, the snow fell softly "
        "on the garden, and for the first time in many years, she was not afraid of what it might say.",
    ),
    # ------------------------------------------------ male voices
    "m-gentleman": (
        "Good evening. May I take your coat? There is a table by the window, if you would like "
        "it. The view of the river is lovely at this hour, and the wine, I am told, is excellent.",
        "Please, allow me. A door is a small thing, but small courtesies are what make a long "
        "day bearable. My father taught me that, and I have never found a reason to forget it.",
        "I am not a man who says these things lightly. But I have enjoyed every minute of this "
        "evening with you. If you would allow it, I would very much like to see you again.",
    ),
    "m-young-hero": (
        "Morning! I packed the map, the rope, and a little too much bread. The village is two "
        "days north if the weather holds. Come on, we can make the river crossing by noon.",
        "I know I am not the strongest, or the smartest. But I am not leaving anybody behind. "
        "Not you, not the villagers, nobody. So if we are doing this, we are doing it together.",
        "When I left home, I thought being a hero meant winning every fight. It does not. It "
        "means getting back up after you lose one. Thanks for helping me up today.",
    ),
    "m-deep-voice": (
        "Sit down. Coffee is on the counter, help yourself. We have a long night ahead, so get "
        "comfortable. I will lay out the plan once, slowly, and then we stick to it.",
        "I do not raise my voice. I never needed to. When I say the meeting is over, it is "
        "over. When I say a deal is done, it is done. People learn that quickly.",
        "My old man used to sit on that porch every evening and watch the trains go by. Never "
        "said much. I understand him better now. Some quiet is worth more than words.",
    ),
    "m-charming-rogue": (
        "Well, hello there. No, do not reach for your purse, I am not that kind of thief. Not "
        "today, anyway. Today I am just a humble traveller with a very good offer for you.",
        "A locked vault, two guards, and a dog with a terrible attitude. Sounds impossible, "
        "right? That is exactly why it will work. Nobody ever guards against impossible.",
        "I have talked my way out of prisons, palaces, and one very angry wedding. But I could "
        "never quite talk my way out of caring about you. Funny how that works.",
    ),
    "m-dark-lord": (
        "You have come a long way to die, little hero. Through my forests, past my walls, into "
        "my very throne room. I almost admire it. Almost. Now kneel, and let us end this properly.",
        "Light, darkness, good, evil. Children's words. There is only will, and the strength to "
        "impose it. I have both. You have neither. That is why this world will be mine.",
        "Once, long ago, I too carried a sword and a dream. I watched that dream burn with "
        "everyone I loved. So no, I will not be saved. I am what the world made me.",
    ),
    "m-elven-prince": (
        "Peace, friend. You stand at the edge of the eastern wood, and my people mean you no "
        "harm. Lower your bow, and walk with me. The path is long, but it is beautiful at dusk.",
        "My father's council would have me wait another hundred years. I will not. The shadow "
        "grows in the south, and while we debate, the forests burn. I ride at dawn.",
        "I have read every song written about your kind, and none of them were right. You are "
        "brief, and bright, and stubborn, like a fire in winter. I am glad to have met you.",
    ),
    "m-dark-elf-warrior": (
        "Stay behind me and keep your torch low. The tunnels ahead are narrow, and something "
        "lives in them that hates the light. If I raise my hand, you stop. No questions.",
        "I have bled for three houses and been betrayed by all of them. So forgive me if I do "
        "not trust your smile. Pay me in coin, keep your word, and we will get along fine.",
        "I had a sister once. Faster than me, braver too. The surface took her. I came up here "
        "looking for revenge, and found only sunlight. It is softer than I expected.",
    ),
    "m-tavern-keeper": (
        "Evening, friend. Shake the snow off and grab a seat near the fire. Ale is fresh, stew "
        "is hot, and the bard is terrible, but he is cheap. What can I get you?",
        "Now listen here. You break a chair in my tavern, you pay for the chair. You break a "
        "nose, you pay for the nose, and then you sleep in the stable. Fair is fair.",
        "Thirty years I have stood behind this bar. Seen young fools become old heroes, and old "
        "heroes become fools again. Drink up, lad. The first round of a new adventure is on me.",
    ),
    "m-shopkeeper": (
        "Welcome, welcome. Swords on the left, armour on the right, potions behind the counter. "
        "Everything is honestly priced, and every blade is sharpened by my own hand.",
        "That one? Excellent eye. Dwarven steel, balanced for a quick hand. Normally sixty gold, "
        "but since it is your first visit, I can do fifty. Shall I wrap it for you?",
        "Business has been slow since the bridge washed out. Some weeks, you are my only "
        "customer. So, thank you. Truly. Come back safe, and tell me all about your travels.",
    ),
    "m-male-narrator": (
        "In the far north, where the winters last half the year, there stood a city built "
        "entirely of grey stone. Its people were quiet and patient, and they kept a secret beneath the ice.",
        "The war had ended, but nobody told the soldiers in the mountains. For three more years "
        "they held the pass, waiting for an enemy that would never come again.",
        "He sat on the porch until the last of the light was gone, thinking of everything he "
        "should have said. Then, at last, he picked up the pen and began to write.",
    ),
}

# Short sample line per voice (the "character sample" preview).
SAMPLES: dict[str, str] = {
    "f-velvet": "Take your time. There is no rush tonight, none at all.",
    "f-siren": "Come a little nearer to the water. The music knows where you belong.",
    "f-temptress": "Sit. No, closer than that. I promise I am much nicer up close.",
    "f-sweetheart": "There you are. I saved you the good seat by the window.",
    "f-whisper": "Shh, keep your voice down. Everyone else is asleep.",
    "f-enchantress": "A charm is not a chain, my dear. It is only an invitation.",
    "f-passion": "How can you stand there so quietly when the whole night is burning?",
    "f-flirt": "Were you looking at me just now? It is fine, I was looking at you first.",
    "f-onee-san": "My, my, working so hard again. Come here and take a break.",
    "f-lady-evelyn": "Tea will be served in the garden room shortly.",
    "f-madame": "In here, the music is soft, the wine is old, and nobody asks questions.",
    "f-noblewoman": "The law applies to every house in this realm, including my own.",
    "f-matriarch": "Everyone sit down, the food is getting cold.",
    "f-empress": "Rise. You may speak, but choose your words with care.",
    "f-countess": "Every portrait in this hall has a story. Which kind will yours be?",
    "f-socialite": "Darling, you made it. Come in, everyone is here.",
    "f-elven-princess": "Rest here a while. No harm may follow you beneath these boughs.",
    "f-high-elf-mage": "You came with a question. Ask it plainly.",
    "f-dark-elf": "Stop. Breathe. Listen to the dark. It always tells you who is listening.",
    "f-elf-ranger": "Keep up, we have six miles before dark.",
    "f-succubus": "Do not worry, I only bite people who ask nicely.",
    "f-vampire-queen": "You have been granted an audience. Use it wisely.",
    "f-witch": "You did not climb all the way up my hill for herbs. What do you want?",
    "f-demoness": "Kneel. Few enter the burning halls twice.",
    "f-angel": "Be at peace. You are safe now. I will keep watch until morning.",
    "f-dragon-queen": "So, the little knight has climbed my mountain. Impressive.",
    "f-tsundere": "It is not like I was waiting for you or anything. Hurry up.",
    "f-kuudere": "You are late. Eleven minutes. It does not matter.",
    "f-yandere": "You do not need anyone else. You have me.",
    "f-dandere": "Um, sorry. I found your notebook in the library. Here.",
    "f-genki-girl": "Wake up, the festival starts today! Come on, let's go!",
    "f-tomboy": "Hey, slowpoke. Winner picks where we eat tonight.",
    "f-teasing-rival": "Second place again, I see. Do not worry, it suits you.",
    "f-mysterious-beauty": "Ask the right question, and you will get the right answer.",
    "f-shopkeeper": "Hi there, welcome in. The fresh bread just came out.",
    "f-tavern-keeper": "Evening, love. Pull up a stool, the stew is hot.",
    "f-guild-receptionist": "Good morning, and welcome to the Adventurers Guild.",
    "f-female-merchant": "Thirty five, and I will throw in the ribbon. Deal?",
    "f-female-innkeeper": "Come in out of the cold, dear. Your room is ready.",
    "f-female-narrator": "The rain had stopped by the time she reached the old station.",
    "m-gentleman": "Good evening. May I take your coat?",
    "m-young-hero": "I am not leaving anybody behind. We do this together.",
    "m-deep-voice": "When I say a deal is done, it is done.",
    "m-charming-rogue": "Nobody ever guards against impossible.",
    "m-dark-lord": "Now kneel, and let us end this properly.",
    "m-elven-prince": "Lower your bow, and walk with me.",
    "m-dark-elf-warrior": "If I raise my hand, you stop. No questions.",
    "m-tavern-keeper": "Shake the snow off and grab a seat near the fire.",
    "m-shopkeeper": "Welcome, welcome. Every blade is sharpened by my own hand.",
    "m-male-narrator": "In the far north, there stood a city built of grey stone.",
}


def takes(pid: str, edits: dict | None = None) -> tuple[str, ...]:
    """A voice's three takes: the user's edited version if there is one, else the default.
    () for a voice without a script (a user's own voice)."""
    e = (edits or {}).get(pid)
    if isinstance(e, (list, tuple)) and len(e) == 3 and all(isinstance(t, str) for t in e):
        return tuple(e)
    return REF_SCRIPTS.get(pid, ())


def word_count(text: str) -> int:
    return len(text.split())
