**Known issues**
- Cannot run by double-clicking python file, have to run from CLI
  - FIXED. Run by double-clicking the .bat file.
- Fixing output report default column width
  - Fixed. Added function to manually select column widths.


**Data we cannot get from report**
- donor number
- classification (UA, MHC, etc.)
    - we will get this eventually when we update ASpace
- archival object ids


**Comments**
- visibility to subect fields
  - DONE
  - Can be sorted using the Auto-filter dropdown and searching with text.
- output to Excel spreadsheet
  - DONE
- is the number of subjects the right way to go about prioritizing?
  - Assigning particular weights to specific subjects?
  - More flexibility, after all it's not supposed to be prescriptive
- Location?
- Base time in backlog on the earliest acquisition
  - DONE, grouped accessions by donor, prioritized by highest ranked individual accession
- Incorporate legacy data, but prefer new subjects if available
  - DONE, counts legacy data as subject score. 1 point if data in identity score, UA collecting area, and MHC collecting area.

**Ideas for subjects**
- Take directly from BHL collecting priorities
  1. U-M History
  2. Politics and public policy
  3. Underrepresented communities
  4. Environment/climate history
  5. Arts, music, culture
- Keeps it very simple with broad, non-overlapping scopes
- Good practical application for the *new* collecting policy!!!

- Carolyn mentioned wanting a way to indicate IHP collections...
  - Could add that as an additional subject heading
  - Could add a BHL classification to indicate, but can't access that in the data until we update.
  - What does Carolyn look at when evaluating IHP collections?

**Re: implementation of legacy data**
- currently, only adds 1 to subject score if ANY 'identity descriptors'
- should add same number of points as # id descriptors?





